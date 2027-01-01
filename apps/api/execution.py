from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request, Response
from inferencegrid.agents.registry import Registry
from inferencegrid.errors import ServiceError
from inferencegrid.observability.logging import correlation_id
from inferencegrid.orchestration.admission import Spec, compile_draft
from inferencegrid.orchestration.contracts import Draft, Limits
from inferencegrid.orchestration.execution import Execution, clock
from inferencegrid.orchestration.lifecycle import TERMINAL, AttemptState, TaskState, WorkflowState
from inferencegrid.persistence.models import (
    ExecutionAttempt,
    ExecutionEvent,
    TaskDependency,
    Workflow,
    WorkflowTask,
)
from inferencegrid.protocols.agents import Report, Result
from pydantic import BaseModel
from sqlalchemy import func, select

from .auth import Owner
from .dependencies import Database, Services
from .workflows import Detail, Match, Store, detail

router = APIRouter(prefix="/workflows", tags=["workflow execution"])
type PageSize = Annotated[int, Query(ge=1, le=100)]
type After = Annotated[int, Query(ge=0, le=2**63 - 1)]


class Valid(BaseModel):
    valid: bool
    ordered_keys: tuple[str, ...]
    effective_limits: Limits


@router.post("/validate")
async def validate(body: Draft, owner: Owner, db: Database, services: Services) -> Valid:
    compiled = await compile_draft(Registry(db, owner.id), body, services.settings.models)
    return Valid(valid=True, ordered_keys=compiled.graph.order, effective_limits=body.limits)


@router.post("/{workflow_id}/start", status_code=202, responses={200: {"model": Detail}})
async def start(
    workflow_id: UUID,
    owner: Owner,
    db: Database,
    match: Match,
    services: Services,
    request: Request,
    response: Response,
    key: Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[\x20-\x7E]{1,128}$")],
) -> Detail:
    if await request.body():
        raise ServiceError(422, "INVALID_REQUEST", "Start takes no body.")
    row, created = await Execution(db, owner.id, workflow_id, services.pool).admit(
        key, match, correlation_id.get(), services.settings.models, services.settings.retry
    )
    if created and services.settings.execution_backend != "serverless":
        db.info["execution"] = (owner.id, row.id, False)
    elif not created:
        response.status_code = 200
    return detail(row, response)


hosted = APIRouter(prefix="/workflows", tags=["hosted execution"])


@hosted.post("/{workflow_id}/execute")
async def execute(workflow_id: UUID, owner: Owner, db: Database) -> dict[str, bool]:
    # Only the transaction moving QUEUED to RUNNING may drive this graph.
    store = Execution(db, owner.id, workflow_id)
    row = await store.lock()
    if row.provider_mode != "groq" or row.state == "CREATED":
        raise ServiceError(409, "NOT_ADMITTED", "Start a hosted workflow first.")
    now = await clock(db)
    if row.deadline and now >= row.deadline:
        await store.stop(row, now, "DEADLINE_EXCEEDED")
    elif await store.begin():
        db.info["execution"] = (owner.id, workflow_id, False)
        return {"claimed": True}
    return {"claimed": False}


@router.post("/{workflow_id}/cancel", status_code=202, responses={200: {"model": Detail}})
async def cancel(
    workflow_id: UUID,
    owner: Owner,
    db: Database,
    request: Request,
    response: Response,
    services: Services,
) -> Detail:
    if await request.body():
        raise ServiceError(422, "INVALID_REQUEST", "Cancellation takes no body.")
    row = await Execution(db, owner.id, workflow_id, services.pool).cancel(correlation_id.get())
    if row.state == "CANCELLING" and services.settings.execution_backend == "serverless":
        await Execution(db, owner.id, workflow_id).stop(row, await clock(db), "OWNER_CANCELLED")
        response.status_code = 200
    elif row.state == "CANCELLING":
        db.info["execution"] = (owner.id, row.id, True)
    else:
        response.status_code = 200
    return detail(row, response)


class TaskView(BaseModel):
    id: UUID
    node_key: str
    agent_id: UUID
    capability: str
    priority: int
    state: TaskState
    revision: int
    remaining: int
    dependencies: list[UUID]
    attempts: int
    retry_at: datetime | None
    ready_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    error_code: str | None
    result: Result | None


class TaskPage(BaseModel):
    items: list[TaskView]
    next_after: UUID | None


async def views(
    store: Store,
    workflow: UUID,
    *,
    single: UUID | None = None,
    after: UUID | None = None,
    limit: int = 32,
) -> TaskPage:
    query = select(WorkflowTask).where(
        WorkflowTask.workflow_id == workflow, WorkflowTask.owner_id == store.owner
    )
    if single:
        query = query.where(WorkflowTask.id == single)
    if after:
        query = query.where(WorkflowTask.id > after)
    tasks = (await store.db.scalars(query.order_by(WorkflowTask.id).limit(limit + 1))).all()
    ids = [n.id for n in tasks[:limit]]
    parents: dict[UUID, list[UUID]] = {i: [] for i in ids}
    for edge in await store.db.scalars(
        select(TaskDependency)
        .where(TaskDependency.workflow_id == workflow, TaskDependency.child_id.in_(ids))
        .order_by(TaskDependency.parent_id)
    ):
        parents[edge.child_id].append(edge.parent_id)
    counts = {
        task: count
        for task, count in await store.db.execute(
            select(ExecutionAttempt.task_id, func.count())
            .where(ExecutionAttempt.task_id.in_(ids))
            .group_by(ExecutionAttempt.task_id)
        )
    }
    items = [
        TaskView(
            id=n.id,
            node_key=n.node_key,
            agent_id=n.agent_id,
            capability=Spec.model_validate(n.spec).task.requirements.required[-1],
            priority=n.priority,
            state=TaskState(n.state),
            revision=n.revision,
            remaining=n.remaining,
            dependencies=parents[n.id],
            attempts=counts.get(n.id, 0),
            retry_at=n.retry_at,
            ready_at=n.ready_at,
            started_at=n.started_at,
            finished_at=n.finished_at,
            error_code=n.error_code,
            result=Result.model_validate(n.result) if n.result else None,
        )
        for n in tasks[:limit]
    ]
    return TaskPage(items=items, next_after=ids[-1] if len(tasks) > limit else None)


@router.get("/{workflow_id}/tasks")
async def tasks(
    workflow_id: UUID, store: Store, limit: PageSize = 25, after: UUID | None = None
) -> TaskPage:
    await store.get(workflow_id)
    return await views(store, workflow_id, after=after, limit=limit)


@router.get("/{workflow_id}/tasks/{task_id}")
async def task(workflow_id: UUID, task_id: UUID, store: Store) -> TaskView:
    await store.get(workflow_id)
    page = await views(store, workflow_id, single=task_id)
    if not page.items:
        raise ServiceError(404, "NOT_FOUND", "Task not found.")
    return page.items[0]


class AttemptView(BaseModel):
    id: UUID
    task_id: UUID
    ordinal: int
    failure_class: str | None
    stop_reason: str | None
    worker_id: UUID | None
    dispatch_id: UUID | None
    stream_id: str | None
    lease_until: datetime | None
    renewed_at: datetime | None
    generation: int
    state: AttemptState
    started_at: datetime
    finished_at: datetime | None
    deadline: datetime
    error_code: str | None
    revision: int


class Attempts(BaseModel):
    items: list[AttemptView]
    next_after: int | None


@router.get("/{workflow_id}/tasks/{task_id}/attempts")
async def attempts(
    workflow_id: UUID, task_id: UUID, store: Store, after: After = 0, limit: PageSize = 25
) -> Attempts:
    await task(workflow_id, task_id, store)
    rows = (
        await store.db.scalars(
            select(ExecutionAttempt)
            .where(ExecutionAttempt.task_id == task_id, ExecutionAttempt.ordinal > after)
            .order_by(ExecutionAttempt.ordinal)
            .limit(limit + 1)
        )
    ).all()
    return Attempts(
        items=[AttemptView.model_validate(a, from_attributes=True) for a in rows[:limit]],
        next_after=rows[limit - 1].ordinal if len(rows) > limit else None,
    )


class Results(BaseModel):
    state: WorkflowState
    complete: bool
    provider_mode: str
    report: Report | None
    tasks: list[TaskView]


@router.get("/{workflow_id}/results")
async def results(workflow_id: UUID, store: Store) -> Results:
    row = await store.get(workflow_id)
    if row.state not in TERMINAL:
        raise ServiceError(409, "NOT_TERMINAL", "Wait for a terminal workflow.")
    complete = row.state == "COMPLETED"
    return Results(
        state=WorkflowState(row.state),
        complete=complete,
        provider_mode=row.provider_mode,
        report=Report.model_validate(row.result) if complete and row.result else None,
        tasks=(await views(store, workflow_id)).items,
    )


class Event(BaseModel):
    seq: int
    kind: str
    created_at: datetime
    correlation_id: UUID
    data: dict[str, Any]


class Events(BaseModel):
    items: list[Event]
    next_after: int | None
    high_watermark: int


@router.get("/{workflow_id}/events")
async def events(
    workflow_id: UUID,
    store: Store,
    after: After = 0,
    limit: PageSize = 25,
    topic: Annotated[str | None, Query(max_length=64)] = None,
) -> Events:
    watermark = await store.db.scalar(
        select(Workflow.event_seq).where(
            Workflow.id == workflow_id, Workflow.owner_id == store.owner
        )
    )
    if watermark is None:
        raise ServiceError(404, "NOT_FOUND", "Workflow not found.")
    # Idle socket heartbeats need ownership and the cursor, no graph or event payload.
    if after >= watermark:
        return Events(items=[], next_after=None, high_watermark=watermark)
    query = select(ExecutionEvent).where(
        ExecutionEvent.workflow_id == workflow_id,
        ExecutionEvent.seq > after,
        ExecutionEvent.seq <= watermark,
    )
    if topic:
        query = query.where(ExecutionEvent.kind == topic)
    rows = (await store.db.scalars(query.order_by(ExecutionEvent.seq).limit(limit + 1))).all()
    return Events(
        items=[Event.model_validate(r, from_attributes=True) for r in rows[:limit]],
        high_watermark=watermark,
        next_after=rows[limit - 1].seq if len(rows) > limit else None,
    )
