"""Deterministic PostgreSQL-backed DAG demonstrations with explicit local probes."""

import asyncio
import json
import secrets
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from inferencegrid.agents.builtins import provision
from inferencegrid.agents.catalog import PRIMARY, Role
from inferencegrid.agents.registry import Registry
from inferencegrid.authentication import Authentication
from inferencegrid.config import Settings, load_settings
from inferencegrid.observability.logging import correlation_id
from inferencegrid.persistence.database import make_engine
from inferencegrid.persistence.models import (
    AgentMessage,
    ExecutionAttempt,
    ExecutionEvent,
    TaskDependency,
    Workflow,
    WorkflowTask,
)

from .contracts import Draft, Edge, Graph, Limits, Node
from .drafts import Drafts
from .exchange import Ticket
from .execution import Execution
from .runner import Supervisor

type Sessions = async_sessionmaker[AsyncSession]
BRANCHES = ("architecture", "dependencies", "performance")
type Scenario = Literal["success", "failure", "cancel", "expand"]


def review(ids: dict[Role, UUID], slots: int = 3, *, expand: bool = False) -> Draft:
    nodes = []

    def add(key: str, role: Role, **data: str | list[str]) -> None:
        nodes.append(
            Node.model_validate(
                dict(key=key, agent_id=ids[role], capability=PRIMARY[role], priority=50, input=data)
            )
        )

    add(
        "plan",
        Role.PLANNER,
        question="Review the fixture declarations and performance hypothesis.",
        expand=list(BRANCHES) if expand else [],
    )
    edges = []
    if expand:
        edges.append(Edge(parent="plan", child="verify"))
    else:
        for topic in BRANCHES:
            add(topic, Role.ANALYSIS, topic=topic)
            edges.extend((Edge(parent="plan", child=topic), Edge(parent=topic, child="verify")))
    add("verify", Role.VERIFIER)
    add("report", Role.SYNTHESIS)
    edges.append(Edge(parent="verify", child="report"))
    return Draft(
        name="Local DAG review",
        provider_mode="test",
        limits=Limits(concurrency=slots),
        graph=Graph(nodes=nodes, edges=edges),
    )


async def account(settings: Settings, sessions: Sessions) -> tuple[UUID, dict[Role, UUID]]:
    if settings.env != "test":
        raise ValueError("Use IG_ENV=test for isolated DAG demonstrations.")
    async with sessions.begin() as db:
        owner = (
            await Authentication(settings).register(
                db, f"dag-{uuid4().hex}@example.org", secrets.token_urlsafe(32)
            )
        ).id
        agents = await provision(Registry(db, owner))
        return owner, {role: agent.id for role, agent in agents.items()}


async def create(settings: Settings, sessions: Sessions, owner: UUID, draft: Draft) -> UUID:
    token = correlation_id.set(uuid4())
    try:
        async with sessions.begin() as db:
            row, _ = await Drafts(db, owner, settings.session_secret.get_secret_value()).create(
                draft, uuid4().hex
            )
            return row.id
    finally:
        correlation_id.reset(token)


async def start(sessions: Sessions, owner: UUID, workflow: UUID) -> None:
    async with sessions.begin() as db:
        await Execution(db, owner, workflow).admit(uuid4().hex, '"1"', uuid4())


async def summary(sessions: Sessions, workflow: UUID) -> dict[str, object]:
    async with sessions() as db:
        row = await db.get(Workflow, workflow)
        assert row
        nodes = list(
            await db.scalars(
                select(WorkflowTask)
                .where(WorkflowTask.workflow_id == workflow)
                .order_by(WorkflowTask.started_at, WorkflowTask.node_key)
            )
        )
        events = list(
            await db.scalars(
                select(ExecutionEvent.kind)
                .where(ExecutionEvent.workflow_id == workflow)
                .order_by(ExecutionEvent.seq)
            )
        )
        return dict(
            workflow=str(row.id),
            state=row.state,
            reason=row.error_code,
            tasks={n.node_key: n.state for n in nodes},
            attempts=await db.scalar(
                select(func.count())
                .select_from(ExecutionAttempt)
                .where(ExecutionAttempt.task_id.in_([n.id for n in nodes]))
            ),
            dependencies=await db.scalar(
                select(func.count())
                .select_from(TaskDependency)
                .where(TaskDependency.workflow_id == workflow)
            ),
            messages=await db.scalar(
                select(func.count())
                .select_from(AgentMessage)
                .where(AgentMessage.workflow_id == workflow)
            ),
            events=len(events),
            validated="workflow.validated" in events,
            generated=row.generated_count,
            context_revision=row.context_revision,
            report=row.result if row.state == "COMPLETED" else None,
        )


async def demonstrate(
    settings: Settings, sessions: Sessions, scenario: Scenario
) -> dict[str, object]:
    owner, ids = await account(settings, sessions)
    draft = review(ids, expand=scenario == "expand")
    if scenario == "failure":
        draft.failure_policy = "continue_independent"
    workflow = await create(settings, sessions, owner, draft)
    barrier = asyncio.Barrier(3)
    entered = asyncio.Event()

    async def probe(t: Ticket) -> None:
        if t.spec.role == Role.ANALYSIS:
            # Synchronization proves all three handlers hold a slot concurrently.
            await asyncio.wait_for(barrier.wait(), timeout=10)
            if scenario == "failure" and t.spec.key == "dependencies":
                raise RuntimeError("Controlled test failure")
            if scenario == "cancel":
                entered.set()
                await asyncio.Event().wait()

    runner = Supervisor(sessions, before=probe)
    await start(sessions, owner, workflow)
    job = runner.launch(owner, workflow)
    try:
        if scenario == "cancel":
            await asyncio.wait_for(entered.wait(), timeout=12)
            async with sessions.begin() as db:
                await Execution(db, owner, workflow).cancel(uuid4())
            runner.launch(owner, workflow, cancel=True)
        await asyncio.wait_for(asyncio.shield(job), timeout=20)
    finally:
        await runner.shutdown()
    result = await summary(sessions, workflow)
    return {"scenario": scenario, "peak": runner.peak, **result}


async def main() -> None:
    settings = load_settings()
    engine = make_engine(settings)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        cases: tuple[Scenario, ...] = ("success", "failure", "cancel", "expand")
        for scenario in cases:
            result = await demonstrate(settings, sessions, scenario)
            print(json.dumps(result))
            if result["peak"] != 3 or result["state"] != {
                "failure": "FAILED",
                "cancel": "CANCELLED",
            }.get(scenario, "COMPLETED"):
                raise RuntimeError("Unexpected demonstration outcome")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
