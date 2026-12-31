"""Worker operations run inside one request transaction, committed before HTTP success."""

import hashlib
import secrets
from dataclasses import replace
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from inferencegrid.agents.catalog import Skill
from inferencegrid.config import ClusterSettings
from inferencegrid.errors import ServiceError
from inferencegrid.orchestration.admission import Spec
from inferencegrid.orchestration.exchange import Exchange, Ticket
from inferencegrid.orchestration.execution import Execution, Lease, clock, conflict
from inferencegrid.orchestration.graph import Ready
from inferencegrid.persistence.models import DispatchOutbox as Outbox
from inferencegrid.persistence.models import ExecutionAttempt as Attempt
from inferencegrid.persistence.models import (
    InferenceCall,
    Worker,
    Workflow,
)
from inferencegrid.persistence.models import WorkflowTask as Task
from inferencegrid.protocols.agents import OUTPUTS

from .protocol import (
    Claim,
    Completion,
    Decision,
    Fence,
    Heartbeat,
    Registration,
    Renewed,
    Session,
    Work,
)
from .relay import coordinate, cutoff, envelope, loads


def rejected() -> ServiceError:
    return ServiceError(403, "WORKER_DENIED", "Worker authorization required.")


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


async def register(
    db: AsyncSession, cfg: ClusterSettings, body: Registration, credential: str
) -> Session:
    if (
        not secrets.compare_digest(credential.encode(), cfg.credential().encode())
        or body.pool != cfg.pool
        or set(body.capabilities) != set(Skill)
    ):
        raise rejected()
    token = secrets.token_urlsafe(48)
    worker = Worker(
        **body.model_dump(),
        token_digest=digest(token),
        heartbeat_at=await clock(db),
        state="AVAILABLE",
    )
    db.add(worker)
    await db.flush()
    return Session(worker_id=worker.id, token=token)


class Control:
    def __init__(self, db: AsyncSession, config: ClusterSettings, worker: Worker):
        self.db = db
        self.cfg = config
        self.worker = worker

    @classmethod
    async def identify(
        cls, db: AsyncSession, config: ClusterSettings, identifier: UUID, instance: UUID, token: str
    ) -> "Control":
        await coordinate(db)
        worker = await db.get(Worker, identifier, with_for_update=True)
        if (
            not worker
            or worker.pool != config.pool
            or worker.instance_id != instance
            or not secrets.compare_digest(digest(token), worker.token_digest)
            or worker.state in ("STALE", "OFFLINE")
            or worker.heartbeat_at <= cutoff(config, await clock(db))
        ):
            raise rejected()
        return cls(db, config, worker)

    async def refresh(self) -> int:
        active = (await loads(self.db, self.cfg.pool)).get(self.worker.id, 0)
        if self.worker.state in ("BUSY", "AVAILABLE"):
            self.worker.state = "BUSY" if active >= self.worker.capacity else "AVAILABLE"
        return active

    async def heartbeat(self, body: Heartbeat) -> Renewed:
        w = self.worker
        active = await self.refresh()
        if body.mode == "offline":
            if active:
                raise conflict()
            w.state = "OFFLINE"
        elif body.mode == "drain":
            w.state = "DRAINING"
        w.heartbeat_at = await clock(self.db)
        authorized = []
        for fence in body.active:
            pair = await self.lookup(fence)
            if pair:
                _, _, attempt = pair
                now = await clock(self.db)
                if attempt.lease_until and now < attempt.lease_until:
                    attempt.renewed_at = now
                    attempt.lease_until = min(
                        attempt.deadline, now + timedelta(seconds=self.cfg.lease_seconds)
                    )
                    attempt.revision += 1
                    authorized.append(attempt.id)
        return Renewed(authorized=tuple(authorized))

    async def lookup(self, fence: Fence) -> tuple[Workflow, Task, Attempt] | None:
        # All distributed mutations share the capacity lock. Owner cancellation
        # takes the workflow lock first, so follow the same order here.
        query = (
            select(Workflow, Task, Attempt)
            .join(Task, Workflow.id == Task.workflow_id)
            .join(Attempt, Task.id == Attempt.task_id)
            .where(
                Workflow.dispatch_pool == self.cfg.pool,
                Workflow.state == "RUNNING",
                Task.state == "RUNNING",
                Attempt.worker_id == self.worker.id,
                Attempt.id == fence.attempt_id,
                Attempt.state == "RUNNING",
                Attempt.generation == fence.generation,
                Task.generation == fence.generation,
            )
        )
        result = (await self.db.execute(query.with_for_update(of=Workflow))).one_or_none()
        if result is None:
            return None
        row, node, attempt = result
        if not attempt.lease_until or await clock(self.db) >= attempt.lease_until:
            return None
        return row, node, attempt

    async def claim(self, body: Claim) -> Decision:
        m = body.message
        w = self.worker
        row = await self.db.get(Workflow, m.workflow_id, with_for_update=True)
        if not row or row.dispatch_pool != self.cfg.pool:
            return Decision(action="ack")
        box = await self.db.get(Outbox, m.dispatch_id, with_for_update=True)
        node = await self.db.get(Task, m.task_id)
        if (
            not box
            or not node
            or box.task_id != m.task_id
            or box.workflow_id != row.id
            or box.pool != w.pool
            or envelope(box, row, node) != m
        ):
            return Decision(action="ack")
        if (
            box.closed_at
            or row.state != "RUNNING"
            or node.state != "READY"
            or node.generation != m.generation
        ):
            box.duplicates += 1
            # An XAUTOCLAIM of the original entry must never acknowledge a
            # live invocation. A second stream ID is a distinct duplicate.
            live = await self.db.scalar(
                select(Attempt.id).where(
                    Attempt.dispatch_id == box.id,
                    Attempt.state == "RUNNING",
                    Attempt.stream_id == body.stream_id,
                )
            )
            return Decision(action="defer" if live else "ack")
        active = await loads(self.db, w.pool)
        if (
            w.state == "DRAINING"
            or active.get(w.id, 0) >= w.capacity
            or sum(active.values()) >= self.cfg.global_slots
            or not set(m.required) <= set(w.capabilities)
            or row.counts.get("RUNNING", 0) >= row.limits["concurrency"]
            or await clock(self.db) >= m.deadline
        ):
            return Decision(action="defer")
        store = Execution(self.db, row.owner_id, row.id, w.pool)
        t = await store.claim(
            Ready(-box.priority, box.created_at, node.id, m.generation),
            Lease(
                w.id, w.instance_id, box.id, body.stream_id, self.cfg.lease_seconds, body.reclaimed
            ),
        )
        box.closed_at = await clock(self.db)
        await self.db.flush()
        try:
            agent, values = await Exchange(store.space, row, t).inputs()
        except ServiceError:
            await store.settle(t, None, None, "NO_ELIGIBLE_AGENT")
            await self.refresh()
            return Decision(action="ack")
        await self.refresh()
        return Decision(
            action="execute",
            work=Work(
                inference=t.inference,
                workflow_id=row.id,
                fence=Fence(attempt_id=t.attempt, generation=t.generation),
                agent=agent,
                task=t.spec.task,
                values=values,
            ),
        )

    async def finish(self, body: Completion) -> Decision:
        found = await self.lookup(body.fence)
        if not found:
            # A wrong generation might still refer to a live entry.
            return Decision(action="defer")
        row, node, attempt = found
        store = Execution(self.db, row.owner_id, row.id, self.cfg.pool)
        t = Ticket(
            row.id,
            row.owner_id,
            Spec.model_validate(node.spec),
            attempt.id,
            attempt.deadline,
            attempt.generation,
            self.worker.id,
        )
        assert attempt.base_revision is not None
        base = attempt.base_revision
        if body.output is None:
            code = (
                await self.db.scalar(
                    select(InferenceCall.error_code)
                    .where(InferenceCall.attempt_id == t.attempt)
                    .order_by(InferenceCall.try_no.desc())
                    .limit(1)
                )
                if row.use_inference
                else None
            )
            await store.settle(t, None, None, code or body.failure or "AGENT_FAILURE")
        else:
            try:
                # No worker has write access to the bus. Replay protocol steps
                # and publish staged output under the same fence as the winner.
                async with self.db.begin_nested():
                    if type(body.output) is not OUTPUTS[t.spec.role]:
                        raise conflict()
                    inv = replace(await store.prepare(t), revision=base)
                    await store.settle(t, inv, body.output, None)
            except (ServiceError, ValueError):
                if not await self.lookup(body.fence):
                    return Decision(action="defer")
                await store.settle(t, None, None, "INVALID_RESULT")
        await self.db.flush()
        # If time ran out during a join release the entire transaction rolls
        # back, including patches, protocol receipts and graph expansion.
        if attempt.lease_until and await clock(self.db) >= attempt.lease_until:
            raise conflict()
        await self.refresh()
        return Decision(action="ack")
