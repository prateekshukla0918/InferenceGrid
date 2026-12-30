"""A single relay with recoverable reservations. No network calls under row locks."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from inferencegrid.config import ClusterSettings
from inferencegrid.orchestration.admission import Spec
from inferencegrid.orchestration.execution import clock
from inferencegrid.persistence.models import DispatchOutbox as Outbox
from inferencegrid.persistence.models import ExecutionAttempt as Attempt
from inferencegrid.persistence.models import (
    Worker,
    Workflow,
)
from inferencegrid.persistence.models import WorkflowTask as Task

from .streams import Dispatch, Streams

type Sessions = async_sessionmaker[AsyncSession]


def envelope(box: Outbox, row: Workflow, node: Task) -> Dispatch:
    assert row.trace_id and row.deadline
    return Dispatch(
        dispatch_id=box.id,
        workflow_id=row.id,
        task_id=node.id,
        generation=box.generation,
        correlation_id=row.trace_id,
        protocol="1.0",
        created_at=box.created_at,
        deadline=row.deadline,
        required=Spec.model_validate(node.spec).task.requirements.required,
    )


@dataclass(frozen=True)
class Reservation:
    message: Dispatch
    token: UUID


async def coordinate(db: AsyncSession) -> None:
    # Serialize distributed capacity decisions across concurrent HTTP handlers.
    await db.execute(select(func.pg_advisory_xact_lock(192318075)))


async def loads(db: AsyncSession, pool: str) -> dict[UUID, int]:
    return {
        worker: count
        for worker, count in await db.execute(
            select(Worker.id, func.count(Attempt.id))
            .join(Attempt, Worker.id == Attempt.worker_id)
            .where(Worker.pool == pool, Attempt.state == "RUNNING")
            .group_by(Worker.id)
        )
    }


def cutoff(config: ClusterSettings, now: datetime) -> datetime:
    return now - timedelta(seconds=config.stale_seconds)


class Relay:
    def __init__(self, config: ClusterSettings, sessions: Sessions, stream: Streams):
        self.config = config
        self.sessions = sessions
        self.stream = stream

    async def reserve(self) -> Reservation | None:
        cfg = self.config
        async with self.sessions.begin() as db:
            await coordinate(db)
            now = await clock(db)
            active = await loads(db, cfg.pool)
            available = sum(
                w.capacity - active.get(w.id, 0)
                for w in await db.scalars(
                    select(Worker).where(
                        Worker.pool == cfg.pool,
                        Worker.heartbeat_at > cutoff(cfg, now),
                        Worker.state.in_(("AVAILABLE", "BUSY")),
                    )
                )
            )
            slots = min(available, cfg.global_slots - sum(active.values()))
            if slots <= 0:
                return None
            # Admission bounds this set to four small DAGs. Count outstanding
            # deliveries against both workflow and pool slots before offering more.
            rows = (
                await db.execute(
                    select(Outbox, Workflow, Task)
                    .join(Workflow, Workflow.id == Outbox.workflow_id)
                    .join(Task, Task.id == Outbox.task_id)
                    .where(
                        Outbox.pool == cfg.pool,
                        Outbox.closed_at.is_(None),
                        Workflow.state == "RUNNING",
                        Workflow.deadline > now,
                        Task.generation == Outbox.generation,
                        Task.state == "READY",
                        Task.remaining == 0,
                    )
                    .order_by(Outbox.priority.desc(), Outbox.created_at, Outbox.task_id)
                    .with_for_update(of=Outbox, skip_locked=True)
                )
            ).all()
            offered = Counter(
                box.workflow_id for box, _, _ in rows if box.published_at or box.relay_token
            )
            for box, row, node in rows:
                if box.available_at > now or (box.relay_until and box.relay_until > now):
                    continue
                if not (box.published_at or box.relay_token):
                    if (
                        offered.total() >= slots
                        or offered[row.id] + row.counts.get("RUNNING", 0)
                        >= row.limits["concurrency"]
                    ):
                        continue
                box.attempts += 1
                box.relay_token = uuid4()
                box.relay_until = now + timedelta(seconds=5)
                return Reservation(envelope(box, row, node), box.relay_token)
        return None

    async def confirm(self, held: Reservation, stream_id: str | None) -> None:
        async with self.sessions.begin() as db:
            box = await db.get(Outbox, held.message.dispatch_id, with_for_update=True)
            if not box or box.relay_token != held.token:
                return
            now = await clock(db)
            box.relay_token = box.relay_until = None
            if stream_id:
                box.stream_id = stream_id
                box.published_at = now
                box.error_code = None
                delay = self.config.reconcile_seconds
            else:
                box.failures += 1
                box.error_code = "BROKER_UNAVAILABLE"
                # Three short attempts then one probe per reconciliation window.
                delay = 0.5 if box.failures < 3 else self.config.reconcile_seconds
            box.available_at = now + timedelta(seconds=delay)

    async def once(self) -> bool:
        held = await self.reserve()
        if not held:
            return False
        try:
            await self.stream.ensure()
            health = await self.stream.health()
            # One entry per potentially pending delivery, even if every
            # reader wakes up together. This also bounds duplicate reoffers.
            if (
                health["backlog"] >= self.config.max_backlog
                or sum(health.values()) >= self.config.max_pending
            ):
                async with self.sessions.begin() as db:
                    box = await db.get(Outbox, held.message.dispatch_id, with_for_update=True)
                    if box and box.relay_token == held.token:
                        box.attempts -= 1
                        box.relay_token = box.relay_until = None
                return False
            identifier = await self.stream.publish(held.message)
        except (RedisError, OSError, TimeoutError):
            await self.confirm(held, None)
            return False
        await self.confirm(held, identifier)
        return True
