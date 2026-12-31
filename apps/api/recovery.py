"""Failure history is a view of terminal tasks, never a second work queue."""

from datetime import datetime
from hashlib import sha256
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Response
from inferencegrid.errors import ServiceError
from inferencegrid.orchestration.contracts import Draft
from inferencegrid.persistence.models import ExecutionAttempt as Attempt
from inferencegrid.persistence.models import ExecutionEvent as Event
from inferencegrid.persistence.models import WorkflowTask as Task
from pydantic import BaseModel
from sqlalchemy import func, select

from .auth import Owner
from .dependencies import Database, Services
from .execution import AttemptView
from .workflows import Detail, Store, detail

router = APIRouter(tags=["recovery"])
LETTERS = "/workflows/{workflow_id}/dead-letters"


class DeadLetter(BaseModel):
    workflow_id: UUID
    task_id: UUID
    node_key: str
    failed_at: datetime
    failure_class: str
    error_code: str
    reason: str
    attempts: list[AttemptView]


@router.get(LETTERS)
async def letters(workflow_id: UUID, store: Store) -> list[DeadLetter]:
    await store.get(workflow_id)
    history: dict[UUID, list[AttemptView]] = {}
    tasks = {}
    for task, attempt in await store.db.execute(
        select(Task, Attempt)
        .join(Attempt, Attempt.task_id == Task.id)
        .where(
            Task.workflow_id == workflow_id, Task.owner_id == store.owner, Task.state == "FAILED"
        )
        .order_by(Task.id, Attempt.ordinal)
    ):
        tasks[task.id] = task
        history.setdefault(task.id, []).append(
            AttemptView.model_validate(attempt, from_attributes=True)
        )
    result = []
    for identifier, attempts in history.items():
        final = attempts[-1]
        if final.stop_reason and final.finished_at and final.failure_class and final.error_code:
            result.append(
                DeadLetter(
                    workflow_id=workflow_id,
                    task_id=identifier,
                    node_key=tasks[identifier].node_key,
                    failed_at=final.finished_at,
                    failure_class=final.failure_class,
                    error_code=final.error_code,
                    reason=final.stop_reason,
                    attempts=attempts,
                )
            )
    return result


@router.post(
    LETTERS + "/{task_id}/redelivery-draft", status_code=201, responses={200: {"model": Detail}}
)
async def redelivery(
    workflow_id: UUID,
    task_id: UUID,
    store: Store,
    services: Services,
    response: Response,
    key: Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[\x20-\x7E]{1,128}$")],
) -> Detail:
    """Copy the authored graph only. The owner must explicitly start the new run."""
    services.throttle.check("draft", str(store.owner), 12)
    source = await store.get(workflow_id)
    letter = next(
        (item for item in await letters(workflow_id, store) if item.task_id == task_id), None
    )
    if not letter:
        raise ServiceError(404, "NOT_FOUND", "Dead letter not found.")
    if source.state != "FAILED" or letter.reason not in ("ATTEMPT_LIMIT", "REASSIGNMENT_LIMIT"):
        raise ServiceError(
            409, "REDELIVERY_DENIED", "Only exhausted transient work can be resubmitted."
        )
    draft = Draft.model_validate(
        dict(
            name=source.name,
            graph=source.definition,
            limits=source.limits,
            provider_mode=source.provider_mode,
            failure_policy=source.failure_policy,
        )
    )
    identity = sha256(f"redelivery:{workflow_id}:{task_id}:{key}".encode()).hexdigest()
    row, created = await store.create(draft, identity)
    if created:
        row.event_seq += 1
        store.db.add(
            Event(
                workflow_id=row.id,
                seq=row.event_seq,
                kind="workflow.redelivery_drafted",
                correlation_id=source.trace_id,
                data={"source": str(workflow_id), "task_id": str(task_id)},
            )
        )
    else:
        response.status_code = 200
    response.headers["Location"] = f"/api/v1/workflows/{row.id}"
    return detail(row, response)


class RecoveryMetrics(BaseModel):
    retry_attempts: int
    mean_retry_wait_ms: float | None
    dead_letters: int
    recovered_workflows: int
    recoveries: int
    mean_recovery_ms: float | None
    failure_classes: dict[str, int]


@router.get("/metrics/recovery")
async def metrics(owner: Owner, db: Database) -> RecoveryMetrics:
    if owner.role != "operator":
        raise ServiceError(403, "FORBIDDEN", "Operator role required.")
    retry = Event.kind == "retry.started"
    recovered = Event.kind == "workflow.recovered"
    summary = (
        (
            await db.execute(
                select(
                    func.count().filter(retry).label("retry_attempts"),
                    func.avg(Event.data["wait_ms"].as_float())
                    .filter(retry)
                    .label("mean_retry_wait_ms"),
                    func.count().filter(Event.kind == "task.dead_lettered").label("dead_letters"),
                    func.count(func.distinct(Event.workflow_id))
                    .filter(recovered)
                    .label("recovered_workflows"),
                    func.count().filter(recovered).label("recoveries"),
                    func.avg(Event.data["duration_ms"].as_float())
                    .filter(recovered)
                    .label("mean_recovery_ms"),
                ).where(
                    Event.kind.in_(("workflow.recovered", "retry.started", "task.dead_lettered"))
                )
            )
        )
        .mappings()
        .one()
    )
    classes = {
        kind: count
        for kind, count in await db.execute(
            select(Attempt.failure_class, func.count())
            .where(Attempt.failure_class.is_not(None))
            .group_by(Attempt.failure_class)
        )
        if kind
    }
    return RecoveryMetrics.model_validate({**summary, "failure_classes": classes})
