"""Restore scheduling state from the transactionally committed graph."""

from collections import Counter
from datetime import datetime
from time import perf_counter

from sqlalchemy import select

from inferencegrid.persistence.models import DispatchOutbox, TaskDependency, Workflow
from inferencegrid.persistence.models import ExecutionAttempt as Attempt
from inferencegrid.persistence.models import WorkflowTask as Task

from .execution import Execution, clock
from .lifecycle import TERMINAL

ACTIVE = ("QUEUED", "RUNNING", "CANCELLING")


async def restore(store: Execution, row: Workflow, now: datetime) -> None:
    """Caller holds the workflow lock. Workers retain authority until lease expiry."""
    start = perf_counter()
    db = store.db
    if row.state in TERMINAL:
        return
    if row.state == "CANCELLING" or not row.deadline or now >= row.deadline:
        await store.stop(row, now, "DEADLINE_EXCEEDED")
        return
    tasks = {
        n.id: n
        for n in await db.scalars(
            select(Task).where(Task.workflow_id == row.id).order_by(Task.id).with_for_update()
        )
    }
    row.counts = dict(Counter(n.state for n in tasks.values()))
    remaining = Counter(
        edge.child_id
        for edge in await db.scalars(
            select(TaskDependency).where(TaskDependency.workflow_id == row.id)
        )
        if tasks[edge.parent_id].state != "SUCCEEDED"
    )
    for task in tasks.values():
        if task.state == "PENDING":
            task.remaining = remaining[task.id]
    if row.state == "QUEUED":
        await store.begin()
    elif row.state == "RUNNING":
        for task in tasks.values():
            if task.state == "PENDING" and not task.remaining:
                store.change(row, task, "READY", now)
        if not store.pool:
            # Only in-process invocations belong to the lost supervisor.
            attempts = await db.scalars(
                select(Attempt)
                .where(
                    Attempt.task_id.in_(tasks),
                    Attempt.state == "RUNNING",
                    Attempt.worker_id.is_(None),
                )
                .order_by(Attempt.task_id)
                .with_for_update()
            )
            for attempt in attempts:
                if row.state != "RUNNING":
                    break
                expired = now >= attempt.deadline
                await store.fail(
                    row,
                    tasks[attempt.task_id],
                    attempt,
                    now,
                    "TIMED_OUT" if expired else "LOST",
                    "TASK_TIMEOUT" if expired else "LOCAL_INTERRUPTION",
                )
        await store.promote(row, now)
    if row.state != "RUNNING":
        return
    repaired = 0
    if store.pool:
        # Preserve pending delivery IDs and relay holds. The existing relay
        # re-offers on expiry, including after complete loss of the stream.
        existing = set(
            (
                await db.execute(
                    select(DispatchOutbox.task_id, DispatchOutbox.generation).where(
                        DispatchOutbox.workflow_id == row.id
                    )
                )
            ).tuples()
        )
        for task in tasks.values():
            if task.state == "READY" and (task.id, task.generation) not in existing:
                store.dispatch(row, task, now)
                repaired += 1
    await db.flush()
    store.event(
        row,
        "workflow.recovered",
        preserved=row.counts.get("SUCCEEDED", 0),
        active=row.counts.get("RUNNING", 0),
        waiting=row.counts.get("RETRY_WAIT", 0),
        repaired_dispatches=repaired,
        context_revision=row.context_revision,
        duration_ms=round((perf_counter() - start) * 1000, 3),
    )
    store.finish(row, await clock(db))
