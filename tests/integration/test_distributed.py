"""Ownership and failure-window tests with real transactions and Redis entries."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from inferencegrid.agents.builtins import instantiate
from inferencegrid.agents.catalog import Skill
from inferencegrid.config import Settings
from inferencegrid.distributed.backend import sweep
from inferencegrid.distributed.control import Control, register
from inferencegrid.distributed.protocol import (
    Claim,
    Completion,
    Decision,
    Heartbeat,
    Registration,
    Session,
)
from inferencegrid.distributed.relay import Relay, Sessions, envelope
from inferencegrid.distributed.streams import Streams
from inferencegrid.errors import ServiceError
from inferencegrid.orchestration.demo import account, create, review
from inferencegrid.orchestration.execution import Execution, clock
from inferencegrid.persistence.database import make_engine
from inferencegrid.persistence.models import DispatchOutbox as Outbox
from inferencegrid.persistence.models import ExecutionAttempt as Attempt
from inferencegrid.persistence.models import (
    User,
    Worker,
    Workflow,
)
from inferencegrid.persistence.models import WorkflowTask as Task
from pydantic import SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.factory import create_app

from .support import client_for, sign_in


def distributed(settings: Settings, **updates: object) -> Settings:
    return settings.model_copy(
        update=dict(pool_name=uuid4().hex, execution_backend="distributed", **updates)
    )


def registration(cfg: Settings) -> Registration:
    return Registration(
        name=uuid4().hex, instance_id=uuid4(), pool=cfg.pool, capacity=1, capabilities=tuple(Skill)
    )


class Run:
    def __init__(self, cfg: Settings, sessions: Sessions, owner: UUID, workflow: UUID):
        self.cfg, self.sessions, self.owner, self.wf = cfg, sessions, owner, workflow
        self.stream = Streams(cfg)
        self.relay = Relay(cfg, sessions, self.stream)
        self.ids: dict[UUID, UUID] = {}

    def store(self, db: AsyncSession) -> Execution:
        return Execution(db, self.owner, self.wf, self.cfg.pool)

    async def worker(self) -> Session:
        async with self.sessions.begin() as db:
            body = registration(self.cfg)
            session = await register(db, self.cfg, body, self.cfg.credential())
            self.ids[session.worker_id] = body.instance_id
            return session

    async def control(self, db: AsyncSession, session: Session) -> Control:
        return await Control.identify(
            db, self.cfg, session.worker_id, self.ids[session.worker_id], session.token
        )

    async def claim(self, worker: Session, claim: Claim) -> Decision:
        async with self.sessions.begin() as db:
            return await (await self.control(db, worker)).claim(claim)

    async def delivery(self) -> Claim:
        assert await self.relay.once()
        delivery = await self.stream.read("reader")
        assert delivery and delivery.dispatch
        return Claim(message=delivery.dispatch, stream_id=delivery.stream_id)

    async def expire(self) -> None:
        async with self.sessions.begin() as db:
            now = await clock(db)
            await db.execute(
                update(Attempt)
                .where(Attempt.worker_id.in_(self.ids), Attempt.state == "RUNNING")
                .values(
                    renewed_at=now - timedelta(seconds=2), lease_until=now - timedelta(seconds=1)
                )
            )


@asynccontextmanager
async def run(cfg: Settings, slots: int = 3) -> AsyncIterator[Run]:
    engine = make_engine(cfg)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner, ids = await account(cfg, sessions)
    draft = review(ids, slots)
    for node in draft.graph.nodes:
        if node.key == "dependencies":
            node.priority = 100
    workflow = await create(cfg, sessions, owner, draft)
    r = Run(cfg, sessions, owner, workflow)
    try:
        async with sessions.begin() as db:
            await r.store(db).admit(uuid4().hex, '"1"', uuid4())
        yield r
    finally:
        async with sessions.begin() as db:
            row = await db.get(Workflow, workflow)
            if row and row.state in ("QUEUED", "RUNNING"):
                await r.store(db).cancel(uuid4())
        await sweep(cfg, sessions)
        await r.stream.close()
        await engine.dispose()


async def test_rollback_bound_backend_and_no_fleet(settings: Settings) -> None:
    async with run(distributed(settings)) as r:
        async with r.sessions() as db:
            await r.store(db).begin()
            await db.flush()
            assert await db.scalar(select(Outbox).where(Outbox.workflow_id == r.wf))
            await db.rollback()
            assert not await db.scalar(select(Outbox).where(Outbox.workflow_id == r.wf))
            with pytest.raises(ServiceError):
                await Execution(db, r.owner, r.wf).begin()
        await sweep(r.cfg, r.sessions)
        assert not await r.relay.reserve()
        async with r.sessions.begin() as db:
            await db.execute(
                update(Workflow).where(Workflow.id == r.wf).values(deadline=func.clock_timestamp())
            )
        await sweep(r.cfg, r.sessions)
        async with r.sessions() as db:
            assert await db.scalar(select(Workflow.state).where(Workflow.id == r.wf)) == "FAILED"
            assert await db.scalar(select(Outbox.closed_at).where(Outbox.workflow_id == r.wf))


async def test_unconfirmed_publish_and_lost_stream_reconciliation(settings: Settings) -> None:
    async with run(distributed(settings, max_pending=1)) as r:
        await r.worker()
        await sweep(r.cfg, r.sessions)
        held = await r.relay.reserve()
        assert held and not await r.relay.reserve()
        await r.stream.ensure()
        first = await r.stream.publish(held.message)
        async with r.sessions.begin() as db:
            await db.execute(
                update(Outbox)
                .where(Outbox.id == held.message.dispatch_id)
                .values(relay_until=func.clock_timestamp())
            )
        assert not await r.relay.once()
        await r.stream.acknowledge(first)
        second = await r.delivery()
        assert second.message == held.message and second.stream_id != first
        await r.stream.acknowledge(second.stream_id)
        async with r.sessions.begin() as db:
            box = await db.get(Outbox, held.message.dispatch_id)
            assert box and box.published_at and box.stream_id == second.stream_id
            box.available_at = await clock(db)
        assert (await r.delivery()).message == held.message


async def test_racing_claims_renewal_stale_context_and_bounded_loss(settings: Settings) -> None:
    async with run(distributed(settings)) as r:
        workers = [await r.worker(), await r.worker()]
        await sweep(r.cfg, r.sessions)
        msg = await r.delivery()
        decisions = await asyncio.gather(*(r.claim(w, msg) for w in workers))
        assert sorted(d.action for d in decisions) == ["defer", "execute"]
        idx = next(i for i, d in enumerate(decisions) if d.work)
        work = decisions[idx].work
        assert work
        winner, other = workers[idx], workers[1 - idx]
        result = Completion(
            fence=work.fence, output=await instantiate(work.agent).receive(work.task, work)
        )
        pulse = Heartbeat(active=(work.fence,))
        async with r.sessions.begin() as db:
            assert not (await (await r.control(db, other)).heartbeat(pulse)).authorized
            assert (await (await r.control(db, other)).finish(result)).action == "defer"
        async with r.sessions.begin() as db:
            w = await r.control(db, winner)
            assert (await w.heartbeat(pulse)).authorized == (work.fence.attempt_id,)
            assert not (
                await w.heartbeat(
                    Heartbeat(active=(work.fence.model_copy(update={"generation": 2}),))
                )
            ).authorized
            assert w.worker.state == "BUSY"
        await r.expire()
        async with r.sessions.begin() as db:
            w = await r.control(db, winner)
            assert not (await w.heartbeat(pulse)).authorized
            assert (await w.finish(result)).action == "defer"
        await sweep(r.cfg, r.sessions)
        new = await r.delivery()
        assert new.message.generation == 2 and new.message.dispatch_id != msg.message.dispatch_id
        assert (await r.claim(other, new)).work
        assert (await r.claim(winner, msg)).action == "ack"
        async with r.sessions.begin() as db:
            assert (await (await r.control(db, winner)).finish(result)).action == "defer"
            row = await db.get(Workflow, r.wf)
            assert (
                row and row.context_revision == 0 and not row.context and row.counts["PENDING"] == 5
            )
        await r.expire()
        await sweep(r.cfg, r.sessions)
        async with r.sessions() as db:
            row = await db.get(Workflow, r.wf)
            assert row and row.state == "FAILED" and row.error_code == "LEASE_EXHAUSTED"
            assert list(
                await db.scalars(
                    select(Attempt.state).where(Attempt.task_id == msg.message.task_id)
                )
            ) == ["LOST", "LOST"]


@pytest.mark.parametrize("limit,global_limit", [(1, 4), (3, 1), (3, 4)])
async def test_priority_and_authoritative_capacity(
    settings: Settings, limit: int, global_limit: int
) -> None:
    async with run(distributed(settings, global_slots=global_limit), slots=limit) as r:
        a, b = await r.worker(), await r.worker()
        await sweep(r.cfg, r.sessions)
        msg = await r.delivery()
        work = (await r.claim(a, msg)).work
        assert work
        async with r.sessions.begin() as db:
            response = await (await r.control(db, a)).finish(
                Completion(
                    fence=work.fence, output=await instantiate(work.agent).receive(work.task, work)
                )
            )
            assert response.action == "ack"
        await r.stream.acknowledge(msg.stream_id)
        first = await r.delivery()
        async with r.sessions() as db:
            assert (
                await db.scalar(select(Task.node_key).where(Task.id == first.message.task_id))
                == "dependencies"
            )
            row, box, node = (
                await db.execute(
                    select(Workflow, Outbox, Task)
                    .select_from(Workflow)
                    .join(Outbox, Workflow.id == Outbox.workflow_id)
                    .join(Task, Task.id == Outbox.task_id)
                    .where(Workflow.id == r.wf, Task.node_key == "performance")
                )
            ).one()
            extra = Claim(message=envelope(box, row, node), stream_id="42-1")
        assert (await r.claim(a, first)).work
        assert (await r.claim(a, extra)).action == "defer"
        allowed = min(limit, global_limit) > 1
        assert bool(await r.relay.reserve()) == allowed
        assert ((await r.claim(b, extra)).action == "execute") == allowed


async def test_worker_auth_metrics_and_log_boundary(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = distributed(settings)
    app = create_app(cfg)
    async with app.router.lifespan_context(app), client_for(app) as http:
        assert (await http.get("health/ready")).status_code == 200
        assert (await http.get("workers")).status_code == 401
        member = await sign_in(http)
        assert (await http.get("metrics/queues")).status_code == 403
        path = "internal/workers"
        body = registration(cfg)
        data = body.model_dump(mode="json")
        assert (
            await http.post(path, json=data, headers={"Authorization": "Bearer invalid"})
        ).status_code == 403
        headers = {"Authorization": "Bearer " + cfg.credential()}
        response = await http.post(path, json=data, headers=headers)
        assert response.status_code == 201
        session = Session.model_validate(response.json())
        assert (await http.post(path, json=data, headers=headers)).status_code == 409
        url = f"{path}/{session.worker_id}/heartbeat"
        headers["X-Worker-Instance"] = str(body.instance_id)
        assert (await http.post(url, json={}, headers=headers)).status_code == 403
        headers["Authorization"] = "Bearer " + session.token
        assert (
            await http.post(url, json={}, headers={**headers, "X-Worker-Instance": str(uuid4())})
        ).status_code == 403
        assert (await http.post(url, json={}, headers=headers)).status_code == 200
        async with app.state.resources.sessions.begin() as db:
            await db.execute(
                update(User).where(User.email_normalized == member["email"]).values(role="operator")
            )
        metrics = (await http.get("metrics/queues")).json()
        assert metrics["available_slots"] == 1 and metrics["broker"] == "ready"
        status = await http.get(f"workers/{session.worker_id}")
        assert status.json()["state"] == "AVAILABLE" and "token" not in status.text
        assert (await http.post(url, json={"mode": "drain"}, headers=headers)).status_code == 200
        assert (await http.get("metrics/queues")).json()["available_slots"] == 0
        assert (await http.post(url, json={"mode": "offline"}, headers=headers)).status_code == 200
        assert (await http.post(url, json={}, headers=headers)).status_code == 403
    logs = capsys.readouterr().out
    assert (
        session.token not in logs and cfg.credential() not in logs and member["email"] not in logs
    )


async def test_redis_outage_readiness(settings: Settings) -> None:
    cfg = distributed(
        settings,
        redis_url=SecretStr("unix:///nonexistent/inferencegrid.sock"),
        readiness_seconds=0.25,
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app), client_for(app) as http:
        assert (await http.get("health/live")).status_code == 200
        response = await http.get("health/ready")
        assert response.status_code == 503 and "nonexistent" not in response.text


async def test_cancelled_completion_and_draining(settings: Settings) -> None:
    async with run(distributed(settings)) as r:
        worker = await r.worker()
        await sweep(r.cfg, r.sessions)
        msg = await r.delivery()
        work = (await r.claim(worker, msg)).work
        assert work
        async with r.sessions.begin() as db:
            w = await r.control(db, worker)
            assert (await w.heartbeat(Heartbeat(mode="drain", active=(work.fence,)))).authorized
        async with r.sessions.begin() as db:
            await r.store(db).cancel(uuid4())
        async with r.sessions.begin() as db:
            w = await r.control(db, worker)
            result = Completion(
                fence=work.fence, output=await instantiate(work.agent).receive(work.task, work)
            )
            assert (await w.finish(result)).action == "defer"
            assert not (await w.heartbeat(Heartbeat(active=(work.fence,)))).authorized
        await sweep(r.cfg, r.sessions)
        assert (await r.claim(worker, msg)).action == "ack"
        async with r.sessions() as db:
            row = await db.get(Workflow, r.wf)
            assert (
                row
                and row.state == "CANCELLED"
                and row.context_revision == 0
                and row.counts["CANCELLED"] == 6
            )


async def test_stale_identity_cannot_revive_or_preempt_valid_lease(settings: Settings) -> None:
    async with run(distributed(settings)) as r:
        original = await r.worker()
        other = await r.worker()
        await sweep(r.cfg, r.sessions)
        message = await r.delivery()
        work = (await r.claim(original, message)).work
        assert work
        async with r.sessions.begin() as db:
            worker = await db.get(Worker, original.worker_id)
            assert worker
            worker.heartbeat_at = await clock(db) - timedelta(seconds=5)
        await sweep(r.cfg, r.sessions)
        async with r.sessions.begin() as db:
            with pytest.raises(ServiceError):
                await r.control(db, original)
            live = await db.get(Attempt, work.fence.attempt_id)
            assert live and live.state == "RUNNING" and live.generation == 1
        reclaimed = await r.stream.reclaim("other", 0)
        assert reclaimed and reclaimed.stream_id == message.stream_id
        assert (
            await r.claim(other, message.model_copy(update={"reclaimed": True}))
        ).action == "defer"
        assert not await r.relay.reserve()


async def test_backlog_and_obsolete_generation(settings: Settings) -> None:
    async with run(distributed(settings, max_backlog=1)) as r:
        worker = await r.worker()
        await sweep(r.cfg, r.sessions)
        assert await r.relay.once()
        async with r.sessions.begin() as db:
            await db.execute(
                update(Outbox)
                .where(Outbox.workflow_id == r.wf)
                .values(available_at=func.clock_timestamp())
            )
        assert not await r.relay.once()
        msg = await r.stream.read("reader")
        assert msg and msg.dispatch
        wrong = msg.dispatch.model_copy(update={"generation": 99})
        assert (
            await r.claim(worker, Claim(message=wrong, stream_id=msg.stream_id))
        ).action == "ack"
        assert (await r.claim(worker, Claim(message=msg.dispatch, stream_id=msg.stream_id))).work


async def test_old_worker_cannot_overwrite_replacement_result(settings: Settings) -> None:
    async with run(distributed(settings)) as r:
        first, second = await r.worker(), await r.worker()
        await sweep(r.cfg, r.sessions)
        original = await r.delivery()
        work = (await r.claim(first, original)).work
        assert work
        output = await instantiate(work.agent).receive(work.task, work)
        await r.expire()
        await sweep(r.cfg, r.sessions)
        replacement = await r.delivery()
        current = (await r.claim(second, replacement)).work
        assert current
        async with r.sessions.begin() as db:
            w = await r.control(db, second)
            assert (await w.finish(Completion(fence=current.fence, output=output))).action == "ack"
        async with r.sessions.begin() as db:
            row = await db.get(Workflow, r.wf)
            assert row and row.context_revision == 1 and row.counts["READY"] == 3
            before = row.context.copy(), row.event_seq
            w = await r.control(db, first)
            assert (await w.finish(Completion(fence=work.fence, output=output))).action == "defer"
        async with r.sessions() as db:
            row = await db.get(Workflow, r.wf)
            node = await db.get(Task, original.message.task_id)
            assert row and (row.context, row.event_seq) == before
            assert node and node.winner_id == current.fence.attempt_id
        await r.stream.acknowledge(original.stream_id)
        assert (await r.stream.health())["pending"] == 1
        await r.stream.acknowledge(replacement.stream_id)


async def test_invalid_remote_result_rolls_back_protocol(settings: Settings) -> None:
    from inferencegrid.protocols.agents import Analysis, Finding

    async with run(distributed(settings)) as r:
        worker = await r.worker()
        await sweep(r.cfg, r.sessions)
        work = (await r.claim(worker, await r.delivery())).work
        assert work
        wrong_role = Analysis(findings=(Finding(category="unverified", claim="not a plan"),))
        async with r.sessions.begin() as db:
            reply = await (await r.control(db, worker)).finish(
                Completion(fence=work.fence, output=wrong_role)
            )
            assert reply.action == "ack"
        async with r.sessions() as db:
            row = await db.get(Workflow, r.wf)
            assert (
                row
                and not row.context
                and row.state == "FAILED"
                and row.error_code == "INVALID_RESULT"
            )
