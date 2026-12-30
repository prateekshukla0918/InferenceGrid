"""Actual distributed demonstrations. Only the test API and owned children are disrupted."""

import asyncio
import json
from uuid import UUID

from inferencegrid.config import Settings, load_settings
from inferencegrid.distributed.relay import Relay, Reservation, envelope
from inferencegrid.distributed.streams import Streams
from inferencegrid.orchestration.execution import clock
from inferencegrid.persistence.models import DispatchOutbox as Box
from inferencegrid.persistence.models import ExecutionAttempt as Attempt
from inferencegrid.persistence.models import ExecutionEvent as Event
from inferencegrid.persistence.models import Workflow
from inferencegrid.persistence.models import WorkflowTask as Task
from pydantic import SecretStr
from sqlalchemy import func, select

from .lab import Lab, cluster

type Outcome = dict[str, object]


async def normal(lab: Lab) -> Outcome:
    first, second = await asyncio.gather(lab.spawn(), lab.spawn())
    wf = await lab.submit()
    rows = await lab.results(wf)
    assert len(rows) == 6
    workers = {
        a.worker_id
        for n, a, _ in rows
        if n.node_key in ("dependencies", "architecture", "performance")
    }
    assert workers == {first.id, second.id}
    return dict(workflow=str(wf), workers=[str(first.id), str(second.id)], winners=6, verified=2)


async def terminate(lab: Lab, stage: str = "executing") -> Outcome:
    victim = await lab.spawn(stage)
    wf = await lab.submit()
    await victim.barrier(stage)
    async with lab.sessions() as db:
        observed = await db.scalar(select(Attempt.state).where(Attempt.worker_id == victim.id))
        assert (
            observed == {"received": None, "executing": "RUNNING", "committed": "SUCCEEDED"}[stage]
        )
        # Capture DB time immediately before terminating only our own subprocess.
        killed = await clock(db)
    assert (await lab.backend.stream.health())["pending"] == 1
    await victim.kill()
    backup = await lab.spawn(standalone=True)
    await lab.state(victim, "STALE")
    rows = await lab.results(wf)
    planner = [a for n, a, _ in rows if n.node_key == "plan"]
    assert sum(a.state == "SUCCEEDED" for a in planner) == 1
    if stage == "executing":
        old, new = planner
        assert old.state == "LOST" and old.generation == 1 and new.generation == 2
        assert new.worker_id == backup.id and old.lease_until and new.started_at >= old.lease_until
        assert old.finished_at
        return dict(
            workflow=str(wf),
            stage=stage,
            attempts=len(rows),
            lost=str(old.id),
            replacement=str(new.id),
            reclaim_ms=round((new.started_at - killed).total_seconds() * 1000, 3),
            expiry_to_claim_ms=round((new.started_at - old.lease_until).total_seconds() * 1000, 3),
        )
    assert len(rows) == 6 and planner[0].worker_id == (
        victim.id if stage == "committed" else backup.id
    )
    return dict(workflow=str(wf), stage=stage, attempts=len(rows))


async def root(lab: Lab, wf: UUID) -> tuple[Box, Task, Workflow]:
    async with lab.sessions() as db:
        box, node, row = (
            await db.execute(
                select(Box, Task, Workflow)
                .select_from(Box)
                .join(Task, Task.id == Box.task_id)
                .join(Workflow, Workflow.id == Box.workflow_id)
                .where(Box.workflow_id == wf, Task.node_key == "plan")
            )
        ).one()
        return box, node, row


async def duplicate(lab: Lab) -> Outcome:
    held = await lab.spawn("executing")
    wf = await lab.submit()
    await held.barrier("executing")
    box, node, row = await root(lab, wf)
    stream = lab.backend.stream
    duplicate_id = await stream.publish(envelope(box, row, node))
    await lab.spawn(standalone=True)
    async with asyncio.timeout(10):
        while True:
            latest, _, _ = await root(lab, wf)
            if latest.duplicates:
                break
            await asyncio.sleep(0.05)
    held.release()
    rows = await lab.results(wf)
    assert len(rows) == 6 and box.stream_id != duplicate_id
    async with lab.sessions() as db:
        ready = await db.scalar(
            select(func.count())
            .select_from(Event)
            .where(Event.workflow_id == wf, Event.kind == "task.ready")
        )
        assert ready == 6
    return dict(workflow=str(wf), winners=6, ready_events=ready, duplicates=latest.duplicates)


class InterruptedRelay(Relay):
    """Drop exactly one confirmation after a real XADD."""

    interrupted = False

    async def confirm(self, held: Reservation, stream_id: str | None) -> None:
        if stream_id and not self.interrupted:
            self.interrupted = True
            return
        await super().confirm(held, stream_id)


async def outage(lab: Lab) -> Outcome:
    worker = await lab.spawn("received")
    unavailable = Streams(
        lab.cfg.model_copy(
            update={"redis_url": SecretStr("unix:///nonexistent/inferencegrid.sock")}
        )
    )
    relay = InterruptedRelay(lab.cfg, lab.sessions, unavailable)
    lab.backend.relay = relay
    try:
        wf = await lab.submit()
        async with asyncio.timeout(12):
            while True:
                async with lab.sessions() as db:
                    failed = await db.scalar(
                        select(Box).where(Box.workflow_id == wf, Box.failures > 0)
                    )
                    if failed:
                        assert not failed.closed_at and not failed.published_at
                        break
                await asyncio.sleep(0.05)
    finally:
        relay.stream = lab.backend.stream
        await unavailable.close()
    await worker.barrier("received")
    assert relay.interrupted
    async with lab.sessions.begin() as db:
        box = await db.get(Box, failed.id, with_for_update=True)
        assert box and box.relay_token and not box.published_at
        # Advance only this reservation to its expiry, keeping the worker
        # behind the receive barrier until a duplicate has been published.
        box.relay_until = await clock(db)
    async with asyncio.timeout(8):
        while True:
            latest, _, _ = await root(lab, wf)
            if latest.published_at:
                break
            await asyncio.sleep(0.03)
    worker.release()
    rows = await lab.results(wf)
    confirmed, _, _ = await root(lab, wf)
    assert confirmed.duplicates >= 1 and len(rows) == 6 and confirmed.attempts >= 3
    return dict(
        workflow=str(wf),
        failures=confirmed.failures,
        offers=confirmed.attempts,
        duplicates=confirmed.duplicates,
        winners=len(rows),
    )


async def cancellation(lab: Lab) -> Outcome:
    held = await lab.spawn("second")
    wf = await lab.submit()
    await held.barrier("executing")
    async with lab.sessions() as db:
        before = await db.get(Workflow, wf)
        assert before and before.counts["READY"] == 2 and before.counts["RUNNING"] == 1
    await lab.cancel(wf)
    row = await lab.terminal(wf, "CANCELLED")
    assert row.counts["CANCELLED"] == 5 and row.context_revision == 1 and not row.result
    held.release()
    await lab.empty()
    async with lab.sessions() as db:
        states = sorted(await db.scalars(select(Attempt.state).where(Attempt.worker_id == held.id)))
        assert states == ["CANCELLED", "SUCCEEDED"]
        assert not await db.scalar(
            select(Box).where(Box.workflow_id == wf, Box.closed_at.is_(None))
        )
        current = await db.get(Workflow, wf)
        assert current and current.context == before.context and current.counts == row.counts
    return dict(workflow=str(wf), ready_at_cancel=2, cancelled=5, accepted=1, attempts=2)


async def draining(lab: Lab) -> Outcome:
    held = await lab.spawn("executing")
    wf = await lab.submit(expand=True)
    await held.barrier("executing")
    held.process.terminate()
    await lab.state(held, "DRAINING")
    held.release()
    assert await asyncio.wait_for(held.process.wait(), 6) == 0
    await lab.state(held, "OFFLINE")
    await lab.spawn(standalone=True)
    rows = await lab.results(wf)
    assert sum(a.worker_id == held.id for _, a, _ in rows) == 1
    assert (await lab.terminal(wf)).generated_count == 3
    return dict(workflow=str(wf), drained=1, generated=3)


CASES = {
    "A": normal,
    "B": terminate,
    "C": duplicate,
    "D": outage,
    "E": cancellation,
    "drain": draining,
}


async def demonstrate(settings: Settings, scenario: str) -> Outcome:
    async with asyncio.timeout(45), cluster(settings) as lab:
        if scenario in ("received", "committed"):
            return await terminate(lab, scenario)
        return await CASES[scenario](lab)


async def main() -> None:
    for case in CASES:
        print(json.dumps({"case": case, **await demonstrate(load_settings(), case)}), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
