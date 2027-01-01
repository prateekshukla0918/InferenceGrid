"""One supervised coordinator per admitted run, bounded by local process capacity."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from time import perf_counter
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from inferencegrid.agents.builtins import instantiate
from inferencegrid.errors import ServiceError
from inferencegrid.inference.engine import Engine
from inferencegrid.persistence.models import Workflow, WorkflowTask
from inferencegrid.protocols.agents import Output

from .exchange import Invocation, Ticket
from .execution import Execution, clock
from .graph import Ready, ReadyQueue
from .lifecycle import TERMINAL
from .recovery import ACTIVE, restore

type Outcome = tuple[list[Ready], bool, datetime | None]
type Hook = Callable[[Ticket], Awaitable[None]]


class Supervisor:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        slots: int = 4,
        *,
        inference: Engine | None = None,
        before: Hook | None = None,
        after: Hook | None = None,
    ):
        if not 1 <= slots <= 4:
            raise ValueError("Expected one to four local slots")
        self.sessions = sessions
        self.inference = inference
        self.capacity = asyncio.BoundedSemaphore(slots)
        self.jobs: dict[UUID, asyncio.Task[None]] = {}
        self.signals: dict[UUID, asyncio.Event] = {}
        self.before = before
        self.after = after
        self.active = 0
        self.peak = 0
        self.scheduling_seconds = 0.0
        self.stopping = False
        self.rescan: asyncio.Task[None] | None = None
        self.pending_scan = False

    async def recover(self) -> None:
        """Only one local supervisor owns the in-process attempts."""
        async with self.sessions() as db:
            runs = (
                await db.execute(
                    select(Workflow.owner_id, Workflow.id).where(
                        Workflow.state.in_(ACTIVE), Workflow.dispatch_pool.is_(None)
                    )
                )
            ).all()
        for owner, workflow in runs:
            async with self.sessions.begin() as db:
                store = Execution(db, owner, workflow)
                row = await store.lock()
                if workflow in self.jobs or self.stopping:
                    continue
                await restore(store, row, await clock(db))
            if row.state == "RUNNING" and not self.stopping:
                self.launch(owner, workflow)

    def request_recovery(self) -> None:
        self.pending_scan = True
        if not self.stopping and (not self.rescan or self.rescan.done()):
            self.rescan = asyncio.create_task(self.resume())

    async def resume(self) -> None:
        # Keep liveness available through a database interruption.
        while not self.stopping:
            try:
                self.pending_scan = False
                await self.recover()
                if not self.pending_scan:
                    return
            except (SQLAlchemyError, OSError):
                await asyncio.sleep(1)

    def launch(self, owner: UUID, workflow: UUID, *, cancel: bool = False) -> asyncio.Task[None]:
        if workflow not in self.jobs:
            signal = asyncio.Event()
            self.signals[workflow] = signal
            self.jobs[workflow] = asyncio.create_task(
                self.supervise(owner, workflow, signal), name=f"run-{workflow}"
            )
        if cancel:
            self.signals[workflow].set()
        return self.jobs[workflow]

    async def shutdown(self) -> None:
        self.stopping = True
        if self.rescan:
            self.rescan.cancel()
            await asyncio.gather(self.rescan, return_exceptions=True)
        for signal in self.signals.values():
            signal.set()
        await asyncio.gather(*tuple(self.jobs.values()), return_exceptions=True)

    async def supervise(self, owner: UUID, workflow: UUID, signal: asyncio.Event) -> None:
        reason = "LOCAL_INTERRUPTION"
        disconnected = False
        driver = asyncio.create_task(self.drive(owner, workflow))
        cancelled = asyncio.create_task(signal.wait())
        try:
            done, _ = await asyncio.wait((driver, cancelled), return_when=asyncio.FIRST_COMPLETED)
            if driver in done:
                await driver
        except TimeoutError:
            reason = "DEADLINE_EXCEEDED"
        except (SQLAlchemyError, OSError):
            disconnected = True
        except ServiceError as exc:
            reason = exc.code
        except Exception:
            reason = "LOCAL_EXECUTION_ERROR"
        finally:
            # Cancellation revokes result authority in PostgreSQL before signalling.
            # The driver drains child tasks before the final transaction closes attempts.
            for job in (driver, cancelled):
                if not job.done():
                    job.cancel()
            await asyncio.gather(driver, cancelled, return_exceptions=True)
            try:
                if not (disconnected or self.stopping):
                    async with self.sessions.begin() as db:
                        store = Execution(db, owner, workflow)
                        row = await store.lock()
                        if row.state not in TERMINAL:
                            await store.stop(row, await clock(db), reason)
            except (SQLAlchemyError, OSError):
                disconnected = True
            except Exception:
                logging.getLogger("inferencegrid.scheduler").error(
                    "Run %s requires inspection", workflow
                )
            finally:
                self.signals.pop(workflow, None)
                self.jobs.pop(workflow, None)
                if disconnected and not (
                    self.inference and self.inference.cfg.execution_backend == "serverless"
                ):
                    self.request_recovery()

    async def drive(self, owner: UUID, workflow: UUID) -> None:
        queue = ReadyQueue()
        scheduling_start = perf_counter()
        async with self.sessions.begin() as db:
            store = Execution(db, owner, workflow)
            started = await store.begin()
            row = await store.lock()
            if row.state != "RUNNING" or not row.deadline:
                return
            concurrency, deadline = row.limits["concurrency"], row.deadline
            if started is None:
                # Rebuild the volatile heap from durable unclaimed generations.
                for node in await db.scalars(
                    select(WorkflowTask).where(
                        WorkflowTask.workflow_id == workflow, WorkflowTask.state == "READY"
                    )
                ):
                    assert node.ready_at
                    queue.push(Ready(-node.priority, node.ready_at, node.id, node.generation))
            due = await store.promote(row, await clock(db))
            for item in store.ready:
                queue.push(item)
        self.scheduling_seconds += perf_counter() - scheduling_start
        running: set[asyncio.Task[Outcome]] = set()
        try:
            async with asyncio.timeout((deadline - datetime.now(UTC)).total_seconds()):
                while running or queue or due:
                    if due and due <= datetime.now(UTC):
                        async with self.sessions.begin() as db:
                            store = Execution(db, owner, workflow)
                            due = await store.promote(await store.lock(), await clock(db))
                            for item in store.ready:
                                queue.push(item)
                    # Reserve a process slot before spawning. Serialize claims in heap
                    # order, release the slot even if cancelled before first execution.
                    while (
                        queue
                        and len(running) < concurrency
                        and not (running and self.capacity.locked())
                    ):
                        await self.capacity.acquire()
                        scheduling_start = perf_counter()
                        try:
                            async with self.sessions.begin() as db:
                                ticket = await Execution(db, owner, workflow).claim(queue.pop())
                            self.scheduling_seconds += perf_counter() - scheduling_start
                            job = asyncio.create_task(self.execute(ticket), name=ticket.spec.key)
                            job.add_done_callback(lambda _: self.capacity.release())
                            running.add(job)
                        except BaseException:
                            self.capacity.release()
                            raise
                    timeout = max(0.0, (due - datetime.now(UTC)).total_seconds()) if due else None
                    if not running:
                        if timeout is None:
                            return
                        await asyncio.sleep(timeout)
                        continue
                    done, _ = await asyncio.wait(
                        running, timeout=timeout, return_when=asyncio.FIRST_COMPLETED
                    )
                    for job in done:
                        released, finished, pending = job.result()
                        if pending and (not due or pending < due):
                            due = pending
                        running.remove(job)
                        if finished:
                            return
                        for item in released:
                            queue.push(item)
        finally:
            for job in running:
                job.cancel()
            await asyncio.gather(*running, return_exceptions=True)

    async def execute(self, t: Ticket) -> Outcome:
        inv: Invocation | None = None
        output: Output | None = None
        error = None
        try:
            async with asyncio.timeout((t.deadline - datetime.now(UTC)).total_seconds()):
                async with self.sessions.begin() as db:
                    inv = await Execution(db, t.owner, t.workflow).prepare(t)
                self.active += 1
                self.peak = max(self.peak, self.active)
                try:
                    if self.before:
                        await self.before(t)
                    answer = None
                    if t.inference:
                        if not self.inference:
                            raise ServiceError(409, "NO_ENGINE", "Inference service unavailable.")
                        answer = await self.inference.generate(t)
                    output = await instantiate(inv.agent, answer).receive(t.spec.task, inv)
                    if self.after:
                        await self.after(t)
                finally:
                    self.active -= 1
        except TimeoutError:
            error = "TASK_TIMEOUT"
        except SQLAlchemyError:
            raise
        except ConnectionError:
            error = "NETWORK_FAILURE"
        except ValidationError:
            error = "INVALID_RESULT"
        except ServiceError as exc:
            error = exc.code
        except Exception:
            error = "AGENT_FAILURE"
        try:
            return await self.commit(t, inv, output, error)
        except (ServiceError, ValidationError) as exc:
            # The unsuccessful publication was rolled back, including context and
            # expansion. Re-acquire authority before recording a permanent failure.
            if error or (isinstance(exc, ServiceError) and exc.code == "INVALID_TRANSITION"):
                raise
            return await self.commit(
                t, inv, None, exc.code if isinstance(exc, ServiceError) else "INVALID_RESULT"
            )

    async def commit(
        self, t: Ticket, inv: Invocation | None, output: Output | None, error: str | None
    ) -> Outcome:
        async with self.sessions.begin() as db:
            store = Execution(db, t.owner, t.workflow)
            await store.settle(t, inv, output, error)
            row = await store.space.workflow()
            due = (
                await store.promote(row, await clock(db)) if row.counts.get("RETRY_WAIT") else None
            )
            return store.ready, row.state in TERMINAL, due
