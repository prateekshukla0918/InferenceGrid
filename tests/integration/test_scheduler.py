import asyncio
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from inferencegrid.agents.builtins import instantiate
from inferencegrid.agents.catalog import Role
from inferencegrid.config import Settings
from inferencegrid.errors import ServiceError
from inferencegrid.orchestration.demo import (
    Scenario,
    Sessions,
    account,
    create,
    demonstrate,
    review,
    start,
    summary,
)
from inferencegrid.orchestration.exchange import Ticket
from inferencegrid.orchestration.execution import Execution
from inferencegrid.orchestration.runner import Supervisor
from inferencegrid.persistence.models import (
    ExecutionAttempt,
    ExecutionEvent,
    TaskDependency,
    Workflow,
    WorkflowTask,
)
from inferencegrid.protocols.agents import Plan
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError


@pytest.mark.parametrize("scenario", ["success", "failure", "cancel", "expand"])
async def test_four_demos(app: FastAPI, settings: Settings, scenario: Scenario) -> None:
    sessions: Sessions = app.state.resources.sessions
    result = await demonstrate(settings, sessions, scenario)
    assert result["peak"] == 3 and result["validated"]
    nodes = result["tasks"]
    assert isinstance(nodes, dict) and nodes["plan"] == "SUCCEEDED"
    if scenario in ("success", "expand"):
        assert result["state"] == "COMPLETED" and result["attempts"] == 6
        assert result["context_revision"] == 6 and result["messages"] == 26
        assert result["generated"] == (3 if scenario == "expand" else 0)
        assert result["dependencies"] == (8 if scenario == "expand" else 7)
        report = result["report"]
        assert isinstance(report, dict)
        assert {f["evidence"]["path"] for f in report["verified"]} == {
            "service.ini",
            "dependencies.txt",
        }
        assert len(report["unresolved"]) == 1
    elif scenario == "failure":
        assert result["state"] == "FAILED" and nodes["dependencies"] == "FAILED"
        assert nodes["verify"] == nodes["report"] == "SKIPPED"
        assert nodes["architecture"] == nodes["performance"] == "SUCCEEDED"
    else:
        assert result["state"] == "CANCELLED" and result["context_revision"] == 1
        assert list(nodes.values()).count("CANCELLED") == 5
    async with sessions() as db:
        workflow = UUID(str(result["workflow"]))
        tasks = {
            n.id: n
            for n in await db.scalars(
                select(WorkflowTask).where(WorkflowTask.workflow_id == workflow)
            )
        }
        attempts = list(
            await db.scalars(
                select(ExecutionAttempt).where(ExecutionAttempt.task_id.in_(tasks.keys()))
            )
        )
        assert len({a.task_id for a in attempts}) == len(attempts) == result["attempts"]
        for a in attempts:
            assert a.finished_at and a.ordinal == 1 and a.state != "RUNNING"
            assert (tasks[a.task_id].winner_id == a.id) == (a.state == "SUCCEEDED")
        for edge in await db.scalars(
            select(TaskDependency).where(TaskDependency.workflow_id == workflow)
        ):
            parent, child = tasks[edge.parent_id], tasks[edge.child_id]
            if child.started_at:
                assert (
                    parent.state == "SUCCEEDED"
                    and parent.finished_at
                    and parent.finished_at <= child.started_at
                )
        events = list(
            await db.scalars(
                select(ExecutionEvent)
                .where(ExecutionEvent.workflow_id == workflow)
                .order_by(ExecutionEvent.seq)
            )
        )
        assert [e.seq for e in events] == list(range(1, len(events) + 1))
        assert events[-1].kind == "workflow." + str(result["state"]).lower()
        assert len({e.correlation_id for e in events[1:]}) == 1
        if scenario == "expand":
            assert sum(e.kind == "graph.expanded" for e in events) == 1


@pytest.mark.parametrize("global_slots", [1, 2])
async def test_process_capacity_and_per_run_priority(
    app: FastAPI, settings: Settings, global_slots: int
) -> None:
    sessions: Sessions = app.state.resources.sessions
    owner, ids = await account(settings, sessions)
    draft = review(ids, slots=1)
    draft.graph.nodes[2].priority = 100
    draft.graph.nodes[3].priority = 1
    keys: dict[UUID, list[str]] = {}
    barrier = asyncio.Barrier(global_slots)

    async def probe(t: Ticket) -> None:
        keys.setdefault(t.workflow, []).append(t.spec.key)
        if t.spec.role == Role.PLANNER:
            await asyncio.wait_for(barrier.wait(), timeout=5)

    runner = Supervisor(sessions, global_slots, before=probe)
    workflows = [await create(settings, sessions, owner, draft) for _ in range(2)]
    for workflow in workflows:
        await start(sessions, owner, workflow)
    await asyncio.gather(*(runner.launch(owner, w) for w in workflows))
    assert runner.peak == global_slots
    for workflow in workflows:
        assert keys[workflow] == [
            "plan",
            "dependencies",
            "architecture",
            "performance",
            "verify",
            "report",
        ]
        assert (await summary(sessions, workflow))["state"] == "COMPLETED"


async def first(sessions: Sessions, owner: UUID, workflow: UUID) -> Ticket:
    async with sessions.begin() as db:
        store = Execution(db, owner, workflow)
        await store.begin()
        item = store.ready[0]
    barrier = asyncio.Barrier(2)

    async def claim() -> Ticket | None:
        await barrier.wait()
        try:
            async with sessions.begin() as db:
                return await Execution(db, owner, workflow).claim(item)
        except ServiceError as exc:
            assert exc.code == "INVALID_TRANSITION"
            return None

    winners = await asyncio.gather(claim(), claim())
    (winner,) = [t for t in winners if t]
    return winner


async def test_claim_rollback_and_concurrent_expansion(app: FastAPI, settings: Settings) -> None:
    sessions: Sessions = app.state.resources.sessions
    owner, ids = await account(settings, sessions)
    workflow = await create(settings, sessions, owner, review(ids, expand=True))
    await start(sessions, owner, workflow)
    try:
        ticket = await first(sessions, owner, workflow)
        async with sessions.begin() as db:
            inv = await Execution(db, owner, workflow).prepare(ticket)
        plan = await instantiate(inv.agent).receive(ticket.spec.task, inv)
        assert isinstance(plan, Plan)
        with pytest.raises(ServiceError, match="AGENT_DENIED"):
            async with sessions.begin() as db:
                await Execution(db, owner, workflow).settle(
                    ticket, inv, plan.model_copy(update={"expand": ()}), None
                )
        with pytest.raises(RuntimeError):
            async with sessions.begin() as db:
                await Execution(db, owner, workflow).settle(ticket, inv, plan, None)
                raise RuntimeError("abort before commit")
        state = await summary(sessions, workflow)
        assert state["generated"] == state["context_revision"] == 0 and state["attempts"] == 1

        async def finish() -> str:
            try:
                async with sessions.begin() as db:
                    await Execution(db, owner, workflow).settle(ticket, inv, plan, None)
                return "ok"
            except ServiceError as exc:
                return exc.code

        assert sorted(await asyncio.gather(finish(), finish())) == ["INVALID_TRANSITION", "ok"]
        state = await summary(sessions, workflow)
        assert state["generated"] == 3 and state["context_revision"] == 1 and state["attempts"] == 1
        with pytest.raises(IntegrityError):
            async with sessions.begin() as db:
                a = await db.get(ExecutionAttempt, ticket.attempt)
                assert a
                db.add(
                    ExecutionAttempt(
                        task_id=a.task_id,
                        generation=1,
                        ordinal=1,
                        started_at=a.started_at,
                        deadline=a.deadline,
                        state="RUNNING",
                    )
                )
        with pytest.raises(IntegrityError):
            async with sessions.begin() as db:
                db.add(
                    TaskDependency(workflow_id=workflow, parent_id=ticket.spec.id, child_id=uuid4())
                )
    finally:
        async with sessions.begin() as db:
            await Execution(db, owner, workflow).cancel(uuid4())
        await Supervisor(sessions).launch(owner, workflow, cancel=True)


@pytest.mark.parametrize("mode", ["task", "workflow", "fail_fast", "before", "late"])
async def test_shutdown_and_deadlines(app: FastAPI, settings: Settings, mode: str) -> None:
    sessions: Sessions = app.state.resources.sessions
    owner, ids = await account(settings, sessions)
    draft = review(ids)
    if mode == "task":
        draft.graph.nodes[0].timeout_seconds = 1
    if mode == "workflow":
        draft.limits.timeout_seconds = 1
    workflow = await create(settings, sessions, owner, draft)
    await start(sessions, owner, workflow)
    waiting = asyncio.Event()
    release = asyncio.Event()

    async def hook(t: Ticket) -> None:
        if mode == "fail_fast" and t.spec.role == Role.ANALYSIS:
            raise RuntimeError("private text")
        if mode in ("late", "task", "workflow"):
            waiting.set()
            await release.wait()

    runner = Supervisor(sessions, after=hook)
    if mode == "before":
        async with sessions.begin() as db:
            await Execution(db, owner, workflow).cancel(uuid4())
    job = runner.launch(owner, workflow)
    if mode == "late":
        await asyncio.wait_for(waiting.wait(), timeout=5)
        async with sessions.begin() as db:
            await Execution(db, owner, workflow).cancel(uuid4())
        # Let a computed result actually reach its guarded commit after cancellation.
        release.set()
    await asyncio.wait_for(job, timeout=8)
    data = await summary(sessions, workflow)
    assert data["report"] is None
    if mode in ("before", "late"):
        assert data["state"] == "CANCELLED" and data["context_revision"] == 0
        assert data["attempts"] == (0 if mode == "before" else 1)
    else:
        assert data["state"] == "FAILED"
        assert (
            data["reason"]
            == {
                "workflow": "DEADLINE_EXCEEDED",
                "task": "TASK_TIMEOUT",
                "fail_fast": "AGENT_FAILURE",
            }[mode]
        )
    async with sessions() as db:
        assert not await db.scalar(
            select(func.count())
            .select_from(ExecutionAttempt)
            .join(WorkflowTask, ExecutionAttempt.task_id == WorkflowTask.id)
            .where(WorkflowTask.workflow_id == workflow, ExecutionAttempt.state == "RUNNING")
        )
        row = await db.get(Workflow, workflow)
        assert row and row.finished_at
        if mode == "task":
            assert (
                await db.scalar(
                    select(ExecutionAttempt.state)
                    .join(WorkflowTask, ExecutionAttempt.task_id == WorkflowTask.id)
                    .where(WorkflowTask.workflow_id == workflow)
                )
                == "TIMED_OUT"
            )
        assert "private text" not in str(data)
