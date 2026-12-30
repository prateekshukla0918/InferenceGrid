"""Paired single-host benchmark using independent, instrumented worker processes."""

import asyncio
import hashlib
import json
import os
import platform
import signal
import subprocess
from pathlib import Path
from statistics import mean, median
from typing import Any

from inferencegrid.config import load_settings
from sqlalchemy import text

from apps.demos.demo import terminate
from apps.demos.lab import Child, Lab, cluster
from apps.demos.probe import usage


async def sample(child: Child) -> dict[str, float]:
    assert child.process.stdout
    child.process.send_signal(signal.SIGUSR2)
    async with asyncio.timeout(5):
        while raw := await child.process.stdout.readline():
            event = json.loads(raw)
            if "usage" in event:
                return dict(event["usage"])
    raise RuntimeError("Child exited before sampling")


async def measure(lab: Lab, workers: list[Child]) -> dict[str, Any]:
    wf = await lab.draft()
    prior = await asyncio.gather(*(sample(child) for child in workers))
    before = usage()
    await lab.admit(wf)
    row = await lab.terminal(wf)
    after = usage()
    post = await asyncio.gather(*(sample(child) for child in workers))
    rows = await lab.results(wf)
    assert len(rows) == 6 and row.queued_at and row.finished_at
    assert row.result and len(row.result["unresolved"]) == 1
    elapsed = (row.finished_at - row.queued_at).total_seconds()
    durations = []
    waits = []
    dispatch = []
    events = []
    details = []
    for node, attempt, box in rows:
        assert attempt.worker_id and box.published_at and attempt.finished_at and node.ready_at
        duration = (attempt.finished_at - attempt.started_at).total_seconds()
        durations.append(duration)
        waits.append((attempt.started_at - node.ready_at).total_seconds() * 1000)
        dispatch.append((box.published_at - box.created_at).total_seconds() * 1000)
        events.extend([(attempt.started_at, 1), (attempt.finished_at, -1)])
        details.append(
            dict(
                task=node.node_key,
                worker=[child.id for child in workers].index(attempt.worker_id),
                started_ms=round((attempt.started_at - row.queued_at).total_seconds() * 1000, 3),
                active_ms=round(duration * 1000, 3),
                queue_ms=round(waits[-1], 3),
                confirmation_ms=round(dispatch[-1], 3),
            )
        )
    active = peak = 0
    for _, delta in sorted(events):
        active += delta
        peak = max(peak, active)
    count = len(workers)
    assert peak <= count
    return dict(
        workflow=str(wf),
        workers=count,
        elapsed_ms=round(elapsed * 1000, 3),
        tasks_per_second=round(6 / elapsed, 3),
        queue_ms=round(mean(waits), 3),
        confirmation_ms=round(mean(dispatch), 3),
        utilization_pct=round(sum(durations) * 100 / (elapsed * count), 3),
        peak=peak,
        control_cpu_ms=round(after["cpu_ms"] - before["cpu_ms"], 3),
        control_peak_mib=round(after["peak_mib"], 3),
        workers_cpu_ms=round(
            sum(b["cpu_ms"] - a["cpu_ms"] for a, b in zip(prior, post, strict=True)), 3
        ),
        workers_peak_sum_mib=round(sum(p["peak_mib"] for p in post), 3),
        tasks=details,
    )


def command(*args: str) -> str:
    return subprocess.check_output(args, text=True).strip()


async def main() -> None:
    settings = load_settings()
    machine = platform.uname()
    host = {
        "arch": machine.machine,
        "os": platform.platform(),
        "cores": os.cpu_count(),
        "python": platform.python_version(),
    }
    if machine.system == "Darwin":
        host.update(
            cpu=command("sysctl", "-n", "machdep.cpu.brand_string"),
            ram_bytes=command("sysctl", "-n", "hw.memsize"),
        )
    runs: list[dict[str, Any]] = []
    for pair in range(1, 6):
        for count in (1, 2) if pair % 2 else (2, 1):
            async with asyncio.timeout(60), cluster(settings) as lab:
                children = list(await asyncio.gather(*(lab.spawn() for _ in range(count))))
                if not runs:
                    async with lab.sessions() as db:
                        postgres = await db.scalar(text("SHOW server_version"))
                    redis = (await lab.backend.stream.client.info("server"))["redis_version"]
                await measure(lab, children)
                runs.append({"pair": pair, **await measure(lab, children)})
    async with asyncio.timeout(45), cluster(settings) as lab:
        loss = await terminate(lab)
    medians = {
        str(count): {
            k: round(median(r[k] for r in runs if r["workers"] == count), 3)
            for k in runs[0]
            if k not in ("pair", "workers", "workflow", "tasks")
        }
        for count in (1, 2)
    }
    print(
        json.dumps(
            dict(
                host=host,
                postgres=postgres,
                redis=redis,
                commit=command("git", "rev-parse", "HEAD"),
                dirty=bool(command("git", "status", "--porcelain")),
                lock_sha256=hashlib.sha256(
                    await asyncio.to_thread(Path("uv.lock").read_bytes)
                ).hexdigest(),
                config=dict(
                    fixture="repository review",
                    tasks=6,
                    delay_ms=50,
                    slots_per_worker=1,
                    workflow_slots=3,
                    global_slots=lab.cfg.global_slots,
                    heartbeat_s=lab.cfg.heartbeat_seconds,
                    stale_s=lab.cfg.stale_seconds,
                    lease_s=lab.cfg.lease_seconds,
                    warmups_per_sample=1,
                ),
                medians=medians,
                loss=loss,
                runs=runs,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
