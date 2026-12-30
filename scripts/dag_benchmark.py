"""A small local orchestration experiment. No inference, workers or Redis."""

import asyncio
import json
import platform
import resource
import sys
from statistics import mean, median
from time import perf_counter, process_time
from uuid import UUID

from inferencegrid.agents.catalog import Role
from inferencegrid.config import Settings, load_settings
from inferencegrid.orchestration.demo import Sessions, account, create, review, start, summary
from inferencegrid.orchestration.exchange import Ticket
from inferencegrid.orchestration.runner import Supervisor
from inferencegrid.persistence.database import make_engine
from inferencegrid.persistence.models import WorkflowTask
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker


async def delay(_: Ticket) -> None:
    await asyncio.sleep(0.05)


async def measure(
    settings: Settings, sessions: Sessions, owner: UUID, agents: dict[Role, UUID], slots: int
) -> dict[str, float]:
    workflow = await create(settings, sessions, owner, review(agents, slots))
    runner = Supervisor(sessions, slots=3, before=delay)
    cpu = process_time()
    began = perf_counter()
    await start(sessions, owner, workflow)
    await runner.launch(owner, workflow)
    elapsed = perf_counter() - began
    cpu_time = process_time() - cpu
    result = await summary(sessions, workflow)
    report = result["report"]
    if (
        result["state"] != "COMPLETED"
        or result["attempts"] != 6
        or not isinstance(report, dict)
        or {f["claim"] for f in report["verified"]}
        != {"Declared component is ledger-reader.", "Declared PostgreSQL version is 17."}
        or len(report["unresolved"]) != 1
        or result["context_revision"] != 6
    ):
        raise RuntimeError("Unexpected benchmark outcome")
    async with sessions() as db:
        nodes = await db.scalars(select(WorkflowTask).where(WorkflowTask.workflow_id == workflow))
        waits = [
            (n.started_at - n.ready_at).total_seconds()
            for n in nodes
            if n.started_at and n.ready_at and n.winner_id
        ]
        if len(waits) != 6:
            raise RuntimeError("Incomplete execution records")
    return dict(
        slots=slots,
        wall_ms=elapsed * 1000,
        tasks=len(waits),
        peak=runner.peak,
        scheduler_ms=runner.scheduling_seconds * 1000,
        mean_ready_ms=mean(waits) * 1000,
        process_cpu_ms=cpu_time * 1000,
    )


async def main() -> None:
    settings = load_settings()
    engine = make_engine(settings)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        owner, agents = await account(settings, sessions)
        for slots in (1, 3):
            await measure(settings, sessions, owner, agents, slots)
        samples = []
        for pair in range(5):
            for slots in (1, 3) if pair % 2 == 0 else (3, 1):
                samples.append(await measure(settings, sessions, owner, agents, slots))
        aggregate = {}
        for slots in (1, 3):
            rows = [r for r in samples if r["slots"] == slots]
            aggregate[slots] = {k: round(median(row[k] for row in rows), 3) for k in rows[0]}
            aggregate[slots]["min_ms"] = min(row["wall_ms"] for row in rows)
            aggregate[slots]["max_ms"] = max(row["wall_ms"] for row in rows)
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        print(
            json.dumps(
                dict(
                    python=platform.python_version(),
                    system=platform.platform(),
                    harness_peak_mib=rss / (1024**2 if sys.platform == "darwin" else 1024),
                    samples=samples,
                    medians=aggregate,
                ),
                indent=2,
            )
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
