"""Single API process with independent scheduling and broker relay loops."""

import asyncio
import logging
from uuid import UUID

from sqlalchemy import func, select, update

from inferencegrid.config import ClusterSettings
from inferencegrid.orchestration.execution import Execution, clock
from inferencegrid.persistence.models import ExecutionAttempt as Attempt
from inferencegrid.persistence.models import (
    Worker,
    Workflow,
)
from inferencegrid.persistence.models import WorkflowTask as Task

from .relay import Relay, Sessions, coordinate, cutoff
from .streams import Streams


async def sweep(cfg: ClusterSettings, sessions: Sessions) -> None:
    async with sessions.begin() as db:
        await coordinate(db)
        now = await clock(db)
        await db.execute(
            update(Worker)
            .where(
                Worker.pool == cfg.pool,
                Worker.state.in_(("AVAILABLE", "BUSY", "DRAINING")),
                Worker.heartbeat_at <= cutoff(cfg, now),
            )
            .values(state="STALE")
        )
        runs = (
            await db.execute(
                select(Workflow.owner_id, Workflow.id).where(
                    Workflow.dispatch_pool == cfg.pool,
                    Workflow.state.in_(("QUEUED", "RUNNING", "CANCELLING")),
                )
            )
        ).all()
    for owner, workflow in runs:
        async with sessions.begin() as db:
            await coordinate(db)
            store = Execution(db, owner, workflow, cfg.pool)
            row = await store.lock()
            now = await clock(db)
            if row.state == "QUEUED":
                await store.begin()
            elif row.state == "CANCELLING" or (row.deadline and now >= row.deadline):
                await store.stop(row, now, "DEADLINE_EXCEEDED")
            elif row.state == "RUNNING":
                await store.promote(row, now)
                expired = await db.execute(
                    select(Task, Attempt)
                    .join(Attempt, Task.id == Attempt.task_id)
                    .where(
                        Task.workflow_id == workflow,
                        Task.state == "RUNNING",
                        Attempt.state == "RUNNING",
                        Attempt.lease_until <= now,
                    )
                    .order_by(Task.id)
                    .with_for_update()
                )
                for node, attempt in expired:
                    if row.state != "RUNNING":
                        break
                    if now >= attempt.deadline:
                        await store.fail(row, node, attempt, now, "TIMED_OUT", "TASK_TIMEOUT")
                        continue
                    losses = await db.scalar(
                        select(func.count())
                        .select_from(Attempt)
                        .where(Attempt.task_id == node.id, Attempt.state == "LOST")
                    )
                    reissue = (losses or 0) < cfg.reassignments
                    store.event(
                        row,
                        "lease.expired",
                        task_id=str(node.id),
                        attempt_id=str(attempt.id),
                        worker_id=str(attempt.worker_id),
                        dispatch_id=str(attempt.dispatch_id),
                        generation=node.generation,
                        reassigned=reissue
                        and node.generation < row.retry_policy.get("max_attempts", 3),
                    )
                    await store.fail(
                        row,
                        node,
                        attempt,
                        now,
                        "LOST",
                        "LEASE_EXPIRED" if reissue else "LEASE_EXHAUSTED",
                    )


class DistributedBackend:
    def __init__(self, sessions: Sessions, config: ClusterSettings):
        config.credential()
        self.sessions = sessions
        self.config = config
        self.stream = Streams(config)
        self.relay = Relay(config, sessions, self.stream)
        self.wake = asyncio.Event()
        self.publish = asyncio.Event()
        self.stopping = False
        self.jobs = [asyncio.create_task(self.loop(publishing=mode)) for mode in (False, True)]

    def launch(self, owner: UUID, workflow: UUID, *, cancel: bool = False) -> None:
        self.wake.set()

    async def loop(self, *, publishing: bool) -> None:
        signal = self.publish if publishing else self.wake
        while not self.stopping:
            signal.clear()
            try:
                if publishing:
                    if await self.relay.once():
                        continue
                else:
                    await sweep(self.config, self.sessions)
                    self.publish.set()
            except Exception as exc:
                logging.getLogger("inferencegrid.http").error(
                    "Control loop failed %s", type(exc).__name__
                )
            try:
                await asyncio.wait_for(signal.wait(), timeout=0.2)
            except TimeoutError:
                pass

    async def shutdown(self) -> None:
        self.stopping = True
        self.wake.set()
        self.publish.set()
        await asyncio.gather(*self.jobs)
        await self.stream.close()
