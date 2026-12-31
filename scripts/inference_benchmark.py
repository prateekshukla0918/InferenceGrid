"""Opt-in real Ollama demonstration. Run once per measurement on test services."""

import asyncio
import json
import platform
from statistics import median
from typing import Any
from uuid import UUID

import httpx
from inferencegrid.agents.catalog import Role
from inferencegrid.config import load_settings
from inferencegrid.inference.catalog import Model, health
from inferencegrid.orchestration.demo import account, create, review
from inferencegrid.persistence.models import InferenceCall
from sqlalchemy import select

from apps.demos.lab import Lab, cluster

QWEN = Model(
    name="qwen2.5:0.5b",
    provider="ollama",
    version="a8b0c51577010a279d933d14c2a8ab4b268079d44c5c8830c0a93900f1827c67",
    capabilities=("extract", "recommend"),
    context=2048,
    memory_mib=1024,
    latency_ms=1000,
)


async def measure(lab: Lab, owner: UUID, ids: dict[Role, UUID], hit: bool) -> dict[str, Any]:
    draft = review(ids)
    draft.provider_mode = "ollama"
    wf = await create(lab.cfg, lab.sessions, owner, draft)
    lab.runs[wf] = owner
    await lab.admit(wf)
    results = await lab.results(wf)
    row = await lab.terminal(wf)
    assert row.queued_at and row.finished_at and row.result and not row.tokens_reserved
    assert len(results) == 6 and len({a.worker_id for _, a, _ in results}) == 2
    async with lab.sessions() as db:
        calls = list(
            await db.scalars(
                select(InferenceCall)
                .where(InferenceCall.workflow_id == wf)
                .order_by(InferenceCall.created_at)
            )
        )
    assert len(calls) == 3 and all(c.mode == "ollama" and c.version == QWEN.version for c in calls)
    assert all(c.state == ("HIT" if hit else "SUCCEEDED") for c in calls)
    assert all(c.usage == ("none" if hit else "reported") for c in calls)
    assert sum(c.charged for c in calls) == row.tokens_used and (row.tokens_used == 0) == hit
    verified = sorted(item["claim"] for item in row.result["verified"])
    assert verified == [
        "Declared PostgreSQL version is 17.",
        "Declared component is ledger-reader.",
    ]
    return dict(
        workflow=str(wf),
        cache="hit" if hit else "miss",
        elapsed_ms=round((row.finished_at - row.queued_at).total_seconds() * 1000, 3),
        provider_ms=sum(c.latency_ms for c in calls),
        input_tokens=sum(c.input_tokens or 0 for c in calls),
        output_tokens=sum(c.output_tokens or 0 for c in calls),
        charged=row.tokens_used,
        verified=verified,
        unresolved=[f["claim"] for f in row.result["unresolved"]],
    )


async def main() -> None:
    cfg = load_settings().model_copy(update={"models": (QWEN,), "inference_cache_seconds": 300})
    if cfg.env != "test":
        raise SystemExit("Use IG_ENV=test")
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{cfg.ollama_port}", trust_env=False
    ) as client:
        if (await health((QWEN,), client))[QWEN.name] != "healthy":
            raise SystemExit(
                "Expected the approved local Qwen artifact. Check the tag, digest and IG_OLLAMA_PORT."
            )
        version = (await client.get("/api/version")).raise_for_status().json()["version"]
        async with asyncio.timeout(120), cluster(cfg) as lab:
            await asyncio.gather(lab.spawn(standalone=True), lab.spawn(standalone=True))
            # Warm the provider without populating any measured owner's cache.
            await measure(lab, *await account(cfg, lab.sessions), False)
            runs: list[dict[str, Any]] = []
            for _ in range(3):
                owner, ids = await account(cfg, lab.sessions)
                miss = await measure(lab, owner, ids, False)
                hit = await measure(lab, owner, ids, True)
                assert miss["unresolved"] == hit["unresolved"]
                runs.extend((miss, hit))
            resident = (await client.get("/api/ps")).raise_for_status().json()["models"]
            loaded = next(m for m in resident if m["digest"] == QWEN.version)
            print(
                json.dumps(
                    dict(
                        ollama=version,
                        model=QWEN.name,
                        digest=QWEN.version,
                        runtime_bytes=loaded["size"],
                        quantization=loaded["details"]["quantization_level"],
                        python=platform.python_version(),
                        workers=2,
                        runs=runs,
                        medians_ms={
                            state: median(r["elapsed_ms"] for r in runs if r["cache"] == state)
                            for state in ("hit", "miss")
                        },
                    ),
                    indent=2,
                )
            )


if __name__ == "__main__":
    asyncio.run(main())
