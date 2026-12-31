"""One isolated control-plane process loss with a live Redis worker."""

import asyncio
import json
import socket
import sys
from time import perf_counter
from uuid import uuid4

import httpx
from inferencegrid.config import load_settings
from inferencegrid.orchestration.demo import account, create, review, summary
from inferencegrid.orchestration.execution import Execution, clock
from inferencegrid.persistence.database import make_engine
from inferencegrid.persistence.models import ExecutionAttempt as Attempt
from inferencegrid.persistence.models import ExecutionEvent, Workflow, WorkflowTask
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .lab import shutdown, spawn_worker, worker_environment


async def main() -> None:
    cfg = load_settings()
    if cfg.env != "test":
        raise SystemExit("Use IG_ENV=test")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    cfg = cfg.model_copy(
        update=dict(
            execution_backend="distributed",
            pool_name=uuid4().hex,
            heartbeat_seconds=0.2,
            stale_seconds=7,
            lease_seconds=9,
        )
    )
    engine = make_engine(cfg)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    processes: list[asyncio.subprocess.Process] = []

    async def start_api() -> asyncio.subprocess.Process:
        env = worker_environment(cfg, url)
        env.update(
            IG_PORT=str(port),
            IG_DATABASE_URL=cfg.database_url.get_secret_value(),
            IG_SESSION_SECRET=cfg.session_secret.get_secret_value(),
            IG_LOG_LEVEL="ERROR",
            IG_MODELS="[]",
        )
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "apps.api.main", env=env
        )
        processes.append(process)
        async with asyncio.timeout(10), httpx.AsyncClient(base_url=url, trust_env=False) as client:
            while process.returncode is None:
                try:
                    if (await client.get("/api/v1/health/ready")).status_code == 200:
                        return process
                except httpx.TransportError:
                    pass
                await asyncio.sleep(0.03)
        raise RuntimeError("API process exited")

    try:
        api = await start_api()
        worker = await spawn_worker(cfg, url, processes, "second")
        owner, ids = await account(cfg, sessions)
        workflow = await create(cfg, sessions, owner, review(ids))
        async with sessions.begin() as db:
            await Execution(db, owner, workflow, cfg.pool).admit(uuid4().hex, '"1"', uuid4())
        await worker.barrier("executing")
        tasks = select(WorkflowTask).where(WorkflowTask.workflow_id == workflow)
        async with sessions() as db:
            planner = (await db.scalars(tasks.where(WorkflowTask.state == "SUCCEEDED"))).one()
            assert planner.node_key == "plan" and planner.winner_id
            active = (
                await db.scalars(
                    select(Attempt).where(
                        Attempt.worker_id == worker.id, Attempt.state == "RUNNING"
                    )
                )
            ).one()
            assert active.lease_until and active.lease_until > await clock(db)
            assert len((await db.scalars(tasks.where(WorkflowTask.state == "READY"))).all()) == 2
        start = perf_counter()
        api.kill()
        await api.wait()
        replacement = await start_api()
        ready = perf_counter()
        async with asyncio.timeout(6):
            while True:
                async with sessions() as db:
                    checkpoint = await db.scalar(
                        select(ExecutionEvent).where(
                            ExecutionEvent.workflow_id == workflow,
                            ExecutionEvent.kind == "workflow.recovered",
                        )
                    )
                    current = await db.get(Attempt, active.id)
                    assert current and current.state == "RUNNING" and current.worker_id == worker.id
                    if (
                        checkpoint
                        and current.renewed_at
                        and current.renewed_at > checkpoint.created_at
                    ):
                        assert checkpoint.data["active"] == checkpoint.data["preserved"] == 1
                        assert current.renewed_at < active.lease_until
                        break
                await asyncio.sleep(0.02)
        resumed = perf_counter()
        worker.release()
        async with asyncio.timeout(15):
            while True:
                async with sessions() as db:
                    row = await db.get(Workflow, workflow)
                    assert row
                    if row.finished_at:
                        assert row.state == "COMPLETED" and row.context_revision == 6
                        winners = {n.id: n for n in await db.scalars(tasks)}
                        assert len(winners) == len({n.winner_id for n in winners.values()}) == 6
                        assert all(n.state == "SUCCEEDED" for n in winners.values())
                        assert (
                            winners[planner.id].winner_id == planner.winner_id
                            and winners[planner.id].result == planner.result
                        )
                        assert winners[active.task_id].winner_id == active.id
                        break
                await asyncio.sleep(0.03)
        finished = perf_counter()
        result = await summary(sessions, workflow)
        assert result["attempts"] == 6 and result["messages"] == 26
        print(
            json.dumps(
                dict(
                    workflow=str(workflow),
                    original_api=api.pid,
                    replacement_api=replacement.pid,
                    active_attempt=str(active.id),
                    planner_winner=str(planner.winner_id),
                    recovery=checkpoint.data,
                    restart_to_ready_ms=round((ready - start) * 1000, 3),
                    restart_to_renewal_observed_ms=round((resumed - start) * 1000, 3),
                    restart_to_completion_observed_ms=round((finished - start) * 1000, 3),
                    state=row.state,
                    attempts=result["attempts"],
                    winners=len(winners),
                    context_revision=row.context_revision,
                ),
                indent=2,
            )
        )
    finally:
        for process in reversed(processes):
            await shutdown(process)
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
