import asyncio
from uuid import UUID, uuid4

import pytest
from inferencegrid.config import Settings
from inferencegrid.distributed.backend import sweep
from inferencegrid.distributed.protocol import Completion
from inferencegrid.inference.provider import FixtureAdapter, InferenceRequest, InferenceResponse
from inferencegrid.orchestration.demo import account, create, review
from inferencegrid.orchestration.exchange import Ticket
from inferencegrid.orchestration.execution import Execution, clock
from inferencegrid.orchestration.retry import RetryPolicy
from inferencegrid.orchestration.runner import Supervisor
from inferencegrid.persistence.models import (
    DispatchOutbox,
    ExecutionAttempt,
    ExecutionEvent,
    User,
    Workflow,
    WorkflowTask,
)
from sqlalchemy import delete, select, update

from apps.api.factory import create_app

from .support import client_for, sign_in
from .test_distributed import distributed, run
from .test_execution_api import body, done, headers, new
from .test_inference import calls, configured
from .test_retry import FAST


@pytest.mark.parametrize("mode", ["permanent", "exhausted", "cancel", "deadline"])
async def test_final_disposition_and_authorization(settings: Settings, mode: str) -> None:
    cfg = settings.model_copy(update={"retry": FAST if mode == "exhausted" else RetryPolicy()})
    app = create_app(cfg)

    async def fail(ticket: Ticket) -> None:
        if mode == "permanent":
            raise RuntimeError("secret failure detail")
        raise ConnectionError("secret endpoint")

    async with (
        app.router.lifespan_context(app),
        client_for(app) as client,
        client_for(app) as other,
    ):
        runner = app.state.resources.supervisor
        runner.before = fail
        draft = await body(client)
        await sign_in(other)
        if mode == "deadline":
            draft["limits"]["timeout_seconds"] = 1
        path = await new(client, draft)
        assert (await client.post(path + "/start", headers=headers())).status_code == 202
        letters = path + "/dead-letters"
        if mode == "cancel":
            async with asyncio.timeout(3):
                while True:
                    if (await client.get(path)).json()["counts_by_state"].get("RETRY_WAIT"):
                        break
                    await asyncio.sleep(0.02)
            tasks = (await client.get(path + "/tasks")).json()["items"]
            assert all(t["state"] == "PENDING" or t["retry_at"] for t in tasks)
            assert (await client.post(path + "/cancel")).status_code == 202
            await done(app)
            assert (await client.get(path)).json()["state"] == "CANCELLED"
            assert (await client.get(letters)).json() == []
            assert (
                sum(t["attempts"] for t in (await client.get(path + "/tasks")).json()["items"]) == 1
            )
            return
        await done(app)
        original = (await client.get(path)).json()
        assert original["state"] == "FAILED"
        assert (await other.get(letters)).status_code == 404
        response = await client.get(letters)
        assert "secret" not in response.text
        (letter,) = response.json()
        expected = {"permanent": "PERMANENT", "exhausted": "ATTEMPT_LIMIT", "deadline": "DEADLINE"}
        assert letter["reason"] == expected[mode]
        assert len(letter["attempts"]) == (2 if mode == "exhausted" else 1)
        assert letter["failure_class"] == ("permanent" if mode == "permanent" else "transient")
        url = letters + "/" + letter["task_id"] + "/redelivery-draft"
        key = {"Idempotency-Key": uuid4().hex}
        assert (await other.post(url, headers=key)).status_code == 404
        response = await client.post(url, headers=key)
        if mode != "exhausted":
            assert response.status_code == 409
            return
        assert response.status_code == 201 and response.json()["state"] == "CREATED"
        assert response.json()["id"] != original["id"]
        assert (await client.post(url, headers=key)).json() == response.json()
        assert (await client.get(path)).json() == original
        assert (await client.get("metrics/recovery")).status_code == 403
        owner = UUID((await client.get("auth/me")).json()["user"]["id"])
        async with app.state.resources.sessions.begin() as db:
            await db.execute(update(User).where(User.id == owner).values(role="operator"))
        metrics = (await client.get("metrics/recovery")).json()
        assert metrics["retry_attempts"] >= 1 and metrics["mean_retry_wait_ms"] > 0
        assert metrics["dead_letters"] >= 1 and metrics["failure_classes"]["transient"] >= 2


@pytest.mark.parametrize("budget", [2144, 16384])
async def test_restart_with_inflight_local_inference(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, budget: int
) -> None:
    entered = asyncio.Event()
    original = FixtureAdapter.generate

    async def stall(self: FixtureAdapter, request: InferenceRequest) -> InferenceResponse:
        entered.set()
        await asyncio.Event().wait()
        raise AssertionError

    monkeypatch.setattr(FixtureAdapter, "generate", stall)
    cfg = configured(settings, retry=FAST)
    first = create_app(cfg)
    async with first.router.lifespan_context(first), client_for(first) as client:
        draft = await body(client)
        draft["limits"]["concurrency"] = 1
        draft["limits"]["token_budget"] = budget
        path = await new(client, draft)
        wf = UUID(path.split("/")[-1])
        assert (await client.post(path + "/start", headers=headers())).status_code == 202
        await asyncio.wait_for(entered.wait(), 4)
        async with first.state.resources.sessions() as db:
            before = await db.get(Workflow, wf)
            assert before and before.context_revision == 1 and before.tokens_reserved == 2144
            planner = await db.scalar(
                select(WorkflowTask).where(
                    WorkflowTask.workflow_id == wf, WorkflowTask.node_key == "plan"
                )
            )
            assert planner and planner.winner_id
    monkeypatch.setattr(FixtureAdapter, "generate", original)
    second = create_app(cfg)
    async with second.router.lifespan_context(second):
        await done(second)
        sessions = second.state.resources.sessions
        records = await calls(sessions, wf)
        assert records[0].state == "REVOKED" and records[0].charged == 2144
        async with sessions() as db:
            row = await db.get(Workflow, wf)
            assert row
            assert row.tokens_reserved == 0 and row.tokens_used == sum(c.charged for c in records)
            assert all(row.context[k] == v for k, v in before.context.items())
            saved = await db.get(WorkflowTask, planner.id)
            assert saved and saved.winner_id == planner.winner_id and saved.result == planner.result
            lost = await db.get(ExecutionAttempt, records[0].attempt_id)
            assert lost and lost.state == "LOST" and lost.error_code == "LOCAL_INTERRUPTION"
            if budget == 2144:
                assert row.state == "FAILED" and len(records) == 1 and row.context_revision == 1
                assert lost.stop_reason == "TOKEN_BUDGET"
            else:
                assert row.state == "COMPLETED" and len(records) == 4 and row.context_revision == 6


async def test_distributed_timer_and_lost_stream(settings: Settings) -> None:
    async with run(distributed(settings, stale_seconds=5)) as r:
        worker = await r.worker()
        await sweep(r.cfg, r.sessions)
        msg = await r.delivery()
        work = (await r.claim(worker, msg)).work
        assert work
        async with r.sessions.begin() as db:
            controller = await r.control(db, worker)
            assert (
                await controller.finish(
                    Completion(fence=work.fence, output=None, failure="NETWORK_FAILURE")
                )
            ).action == "ack"
        await r.stream.acknowledge(msg.stream_id)
        await sweep(r.cfg, r.sessions, recovering=True)
        async with r.sessions.begin() as db:
            task = await db.get(WorkflowTask, msg.message.task_id)
            assert task and task.state == "RETRY_WAIT" and task.retry_at and task.generation == 1
            event = await db.scalar(
                select(ExecutionEvent).where(
                    ExecutionEvent.workflow_id == r.wf, ExecutionEvent.kind == "workflow.recovered"
                )
            )
            assert event and event.data["waiting"] == 1
            task.retry_at = await clock(db)
        await asyncio.gather(sweep(r.cfg, r.sessions), sweep(r.cfg, r.sessions))
        assert await r.relay.once()
        # Only this test's randomly named pool. Simulate loss after XADD confirmation.
        await r.stream.client.delete(r.stream.key)

        async with r.sessions.begin() as db:
            box = (
                await db.scalars(
                    select(DispatchOutbox).where(
                        DispatchOutbox.workflow_id == r.wf, DispatchOutbox.generation == 2
                    )
                )
            ).one()
            box.available_at = await clock(db)
        await sweep(r.cfg, r.sessions, recovering=True)
        retry = await r.delivery()
        assert retry.message.dispatch_id == box.id
        assert (await r.claim(worker, retry)).action == "execute"
        assert (await r.claim(worker, msg)).action == "ack"
        async with r.sessions.begin() as db:
            assert (
                await (await r.control(db, worker)).finish(
                    Completion(fence=work.fence, output=None)
                )
            ).action == "defer"


async def test_restart_honors_original_backoff_and_expanded_dependencies(
    settings: Settings,
) -> None:

    waiting = asyncio.Event()

    async def disconnect(ticket: Ticket) -> None:
        if ticket.spec.depth and not waiting.is_set():
            waiting.set()
            raise ConnectionError

    app = create_app(settings)
    async with app.router.lifespan_context(app):
        runner: Supervisor = app.state.resources.supervisor
        runner.before = disconnect
        owner, ids = await account(settings, runner.sessions)
        wf = await create(settings, runner.sessions, owner, review(ids, slots=1, expand=True))
        async with runner.sessions.begin() as db:
            await Execution(db, owner, wf).admit(
                uuid4().hex, '"1"', uuid4(), retry=RetryPolicy(max_delay_seconds=1)
            )
        runner.launch(owner, wf)
        await asyncio.wait_for(waiting.wait(), 4)
        async with asyncio.timeout(3):
            while True:
                async with runner.sessions() as db:
                    task = await db.scalar(
                        select(WorkflowTask).where(
                            WorkflowTask.workflow_id == wf, WorkflowTask.state == "RETRY_WAIT"
                        )
                    )
                    if task:
                        assert task.retry_at
                        break
                await asyncio.sleep(0.01)
    # A new configuration cannot resample an admitted timer or erase the pinned policy.
    replacement = create_app(settings.model_copy(update={"retry": RetryPolicy(max_attempts=1)}))
    async with replacement.router.lifespan_context(replacement):
        await done(replacement)
        async with replacement.state.resources.sessions() as db:
            row = await db.get(Workflow, wf)
            assert (
                row
                and row.state == "COMPLETED"
                and row.generated_count == 3
                and row.context_revision == 6
            )
            attempts = list(
                await db.scalars(
                    select(ExecutionAttempt)
                    .where(ExecutionAttempt.task_id == task.id)
                    .order_by(ExecutionAttempt.ordinal)
                )
            )
            assert (
                len(attempts) == 2
                and attempts[1].started_at >= task.retry_at
                and attempts[1].state == "SUCCEEDED"
            )
            expanded = list(
                await db.scalars(
                    select(ExecutionEvent).where(
                        ExecutionEvent.workflow_id == wf, ExecutionEvent.kind == "graph.expanded"
                    )
                )
            )
            assert len(expanded) == 1


async def test_missing_dispatch_and_dependency_counters_are_rebuilt(settings: Settings) -> None:
    async with run(distributed(settings)) as r:
        await sweep(r.cfg, r.sessions)
        async with r.sessions.begin() as db:
            await db.execute(delete(DispatchOutbox).where(DispatchOutbox.workflow_id == r.wf))
            await db.execute(
                update(WorkflowTask)
                .where(WorkflowTask.workflow_id == r.wf, WorkflowTask.node_key == "verify")
                .values(remaining=0)
            )
        await sweep(r.cfg, r.sessions, recovering=True)
        await sweep(r.cfg, r.sessions, recovering=True)
        async with r.sessions() as db:
            offers = list(
                await db.scalars(select(DispatchOutbox).where(DispatchOutbox.workflow_id == r.wf))
            )
            assert len(offers) == 1 and offers[0].generation == 1
            join = await db.scalar(
                select(WorkflowTask).where(
                    WorkflowTask.workflow_id == r.wf, WorkflowTask.node_key == "verify"
                )
            )
            assert join and join.state == "PENDING" and join.remaining == 3
            events = await db.scalars(
                select(ExecutionEvent)
                .where(
                    ExecutionEvent.workflow_id == r.wf, ExecutionEvent.kind == "workflow.recovered"
                )
                .order_by(ExecutionEvent.seq)
            )
            assert [e.data["repaired_dispatches"] for e in events] == [1, 0]
