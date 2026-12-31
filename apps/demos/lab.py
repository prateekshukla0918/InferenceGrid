"""Bounded loopback harness with fresh test namespaces and OS child processes."""

import asyncio
import json
import os
import signal
import socket
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4

import uvicorn
from inferencegrid.config import Settings
from inferencegrid.distributed.backend import DistributedBackend, sweep
from inferencegrid.orchestration.demo import account, create, review
from inferencegrid.orchestration.execution import Execution
from inferencegrid.orchestration.lifecycle import TERMINAL
from inferencegrid.persistence.models import DispatchOutbox as Box
from inferencegrid.persistence.models import ExecutionAttempt as Attempt
from inferencegrid.persistence.models import TaskDependency as Edge
from inferencegrid.persistence.models import (
    Worker,
    Workflow,
)
from inferencegrid.persistence.models import WorkflowTask as Task
from sqlalchemy import select

from apps.api.factory import create_app


@dataclass
class Child:
    process: asyncio.subprocess.Process
    id: UUID

    def release(self) -> None:
        self.process.send_signal(signal.SIGUSR1)

    async def barrier(self, stage: str) -> None:
        assert self.process.stdout
        async with asyncio.timeout(12):
            while line := await self.process.stdout.readline():
                event = json.loads(line)
                if event["event"] == "barrier":
                    assert event["stage"] == stage
                    return
        raise RuntimeError("Worker exited before barrier")

    async def kill(self) -> None:
        self.process.kill()
        assert await self.process.wait() == -signal.SIGKILL


async def shutdown(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        process.terminate()
        try:
            await asyncio.wait_for(process.wait(), 3)
        except TimeoutError:
            process.kill()
            await process.wait()


def worker_environment(cfg: Settings, url: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("IG_")}
    env.update(
        IG_ENV="test",
        IG_WORKER_API=url,
        IG_POOL_NAME=cfg.pool_name,
        IG_REDIS_URL=cfg.broker(),
        IG_WORKER_SECRET=cfg.credential(),
        IG_EXECUTION_BACKEND="distributed",
        IG_HEARTBEAT_SECONDS=str(cfg.heartbeat_seconds),
        IG_STALE_SECONDS=str(cfg.stale_seconds),
        IG_LEASE_SECONDS=str(cfg.lease_seconds),
    )
    return env


async def spawn_worker(
    cfg: Settings,
    url: str,
    processes: list[asyncio.subprocess.Process],
    hold: str,
    *,
    standalone: bool = False,
) -> Child:
    env = worker_environment(cfg, url)
    name = "probe-" + uuid4().hex[:10]
    args = ["apps.worker.main", "--name", name] if standalone else ["apps.demos.probe", name, hold]
    p = await asyncio.create_subprocess_exec(
        sys.executable, "-m", *args, env=env, stdout=asyncio.subprocess.PIPE
    )
    processes.append(p)
    assert p.stdout
    first = await asyncio.wait_for(p.stdout.readline(), 12)
    assert first, "Worker failed to register"
    event = json.loads(first)
    assert event["event"] == "registered"
    return Child(p, UUID(event["worker_id"]))


class Lab:
    def __init__(self, backend: DistributedBackend, cfg: Settings, url: str):
        self.backend = backend
        self.sessions = backend.sessions
        self.cfg = cfg
        self.url = url
        self.processes: list[asyncio.subprocess.Process] = []
        self.runs: dict[UUID, UUID] = {}

    async def spawn(self, hold: str = "", *, standalone: bool = False) -> Child:
        return await spawn_worker(self.cfg, self.url, self.processes, hold, standalone=standalone)

    async def submit(self, *, expand: bool = False) -> UUID:
        workflow = await self.draft(expand=expand)
        await self.admit(workflow)
        return workflow

    async def draft(self, *, expand: bool = False) -> UUID:
        owner, ids = await account(self.cfg, self.sessions)
        workflow = await create(self.cfg, self.sessions, owner, review(ids, expand=expand))
        self.runs[workflow] = owner
        return workflow

    async def admit(self, workflow: UUID) -> None:
        owner = self.runs[workflow]
        async with self.sessions.begin() as db:
            await Execution(db, owner, workflow, self.cfg.pool).admit(
                uuid4().hex, '"1"', uuid4(), self.cfg.models, self.cfg.retry
            )
        self.backend.launch(owner, workflow)

    async def cancel(self, workflow: UUID) -> None:
        owner = self.runs[workflow]
        async with self.sessions.begin() as db:
            await Execution(db, owner, workflow, self.cfg.pool).cancel(uuid4())
        self.backend.launch(owner, workflow, cancel=True)

    async def state(self, child: Child, state: str) -> None:
        async with asyncio.timeout(8):
            while True:
                async with self.sessions() as db:
                    if await db.scalar(select(Worker.state).where(Worker.id == child.id)) == state:
                        return
                await asyncio.sleep(0.03)

    async def terminal(self, wf: UUID, expected: str = "COMPLETED") -> Workflow:
        async with asyncio.timeout(20):
            while True:
                async with self.sessions() as db:
                    row = await db.get(Workflow, wf)
                    assert row
                    if row.state in TERMINAL:
                        assert row.state == expected, (row.state, row.error_code)
                        return row
                await asyncio.sleep(0.03)

    async def empty(self) -> None:
        async with asyncio.timeout(8):
            while True:
                if not sum((await self.backend.stream.health()).values()):
                    return
                await asyncio.sleep(0.05)

    async def results(self, wf: UUID) -> list[tuple[Task, Attempt, Box]]:
        row = await self.terminal(wf)
        assert row.context_revision == 6 and row.result and len(row.result["verified"]) == 2
        async with self.sessions() as db:
            rows = await db.execute(
                select(Task, Attempt, Box)
                .select_from(Task)
                .join(Attempt, Task.id == Attempt.task_id)
                .join(Box, Box.id == Attempt.dispatch_id)
                .where(Task.workflow_id == wf)
                .order_by(Attempt.started_at)
            )
            data = [(n, a, b) for n, a, b in rows]
            winners = {
                n.id: a for n, a, _ in data if a.state == "SUCCEEDED" and n.winner_id == a.id
            }
            assert len(winners) == 6
            for edge in await db.scalars(select(Edge).where(Edge.workflow_id == wf)):
                end = winners[edge.parent_id].finished_at
                assert end and end <= winners[edge.child_id].started_at
        await self.empty()
        return data

    async def close(self) -> None:
        await asyncio.gather(*(shutdown(p) for p in self.processes))
        for wf in self.runs:
            async with self.sessions() as db:
                row = await db.get(Workflow, wf)
                active = row and row.state in ("RUNNING", "QUEUED")
            if active:
                await self.cancel(wf)
        await sweep(self.cfg, self.sessions)


@asynccontextmanager
async def cluster(settings: Settings) -> AsyncIterator[Lab]:
    if settings.env != "test":
        raise ValueError("Set IG_ENV=test for infrastructure demonstrations.")
    cfg = settings.model_copy(
        update=dict(
            pool_name=uuid4().hex,
            execution_backend="distributed",
            log_level="ERROR",
            heartbeat_seconds=0.2,
            stale_seconds=1.0,
            lease_seconds=2.0,
        )
    )
    app = create_app(cfg)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(
            uvicorn.Config(app, log_config=None, access_log=False, timeout_graceful_shutdown=3)
        )
        job = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if job.done():
                        raise RuntimeError("HTTP server failed to start")
                    await asyncio.sleep(0.02)
            lab = Lab(app.state.resources.supervisor, cfg, url)
            try:
                yield lab
            finally:
                await lab.close()
        finally:
            server.should_exit = True
            await asyncio.wait_for(job, 8)
