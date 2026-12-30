"""Only simulated calls in CI. The Ollama benchmark is an explicit local command."""

import asyncio
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from inferencegrid.config import Settings
from inferencegrid.inference.catalog import Model
from inferencegrid.inference.engine import Engine
from inferencegrid.inference.provider import (
    FixtureAdapter,
    InferenceRequest,
    InferenceResponse,
    ProviderError,
)
from inferencegrid.orchestration.demo import Sessions, account, create, review
from inferencegrid.orchestration.execution import Execution
from inferencegrid.orchestration.runner import Supervisor
from inferencegrid.persistence.models import (
    InferenceCache,
    User,
    Workflow,
)
from inferencegrid.persistence.models import InferenceCall as Call
from sqlalchemy import select, update

from apps.api.factory import create_app
from apps.demos.lab import cluster

from .support import client_for
from .test_execution_api import body, done, headers, new

FIXTURE = Model(
    name="fixture:1",
    version="fixture-1",
    provider="test",
    capabilities=("recommend", "extract"),
    memory_mib=1,
    latency_ms=1,
)
SECOND = FIXTURE.model_copy(update={"name": "fixture:2", "version": "fixture-2", "latency_ms": 2})


def configured(
    settings: Settings, models: tuple[Model, ...] = (FIXTURE,), **values: object
) -> Settings:
    return settings.model_copy(update={"models": models, "inference_cache_seconds": 300, **values})


async def calls(sessions: Sessions, workflow: UUID) -> list[Call]:
    async with sessions() as db:
        return list(
            await db.scalars(
                select(Call).where(Call.workflow_id == workflow).order_by(Call.created_at)
            )
        )


async def test_cache_ownership_and_protected_dashboard(settings: Settings) -> None:
    app = create_app(configured(settings))
    async with app.router.lifespan_context(app), client_for(app) as owner, client_for(app) as other:
        assert (await owner.get("models")).status_code == 401
        draft = await body(owner)
        second = await body(other)
        assert (await owner.get("models")).status_code == 403
        assert (await owner.get("metrics/inference")).status_code == 403
        for client, graph, expected in (
            (owner, draft, "MISS"),
            (owner, draft, "HIT"),
            (other, second, "MISS"),
        ):
            path = await new(client, graph)
            assert (await client.post(path + "/start", headers=headers())).status_code == 202
            await done(app)
            result = (await client.get(path)).json()
            assert result["state"] == "COMPLETED" and result["tokens_reserved"] == 0
            ledger = await client.get(path + "/inference")
            assert ledger.status_code == 200 and "ledger-reader" not in ledger.text
            rows = ledger.json()
            assert len(rows) == 3 and {r["cache_status"] for r in rows} == {expected}
            assert sum(r["charged"] for r in rows) == result["tokens_used"]
            assert (result["tokens_used"] == 0) == (expected == "HIT")
            if client is owner:
                assert (await other.get(path + "/inference")).status_code == 404
        identifier = UUID((await owner.get("auth/me")).json()["user"]["id"])
        async with app.state.resources.sessions.begin() as db:
            await db.execute(update(User).where(User.id == identifier).values(role="operator"))
        assert (await owner.get("models")).json()[0]["health"] == "healthy"
        assert any(group["hits"] >= 3 for group in (await owner.get("metrics/inference")).json())


async def single(
    cfg: Settings, sessions: Sessions, budget: int = 16384
) -> tuple[Workflow, list[Call]]:
    owner, ids = await account(cfg, sessions)
    draft = review(ids)
    draft.graph.nodes = draft.graph.nodes[1:2]
    draft.graph.edges = []
    draft.limits.token_budget = budget
    wf = await create(cfg, sessions, owner, draft)
    async with sessions.begin() as db:
        await Execution(db, owner, wf).admit(uuid4().hex, '"1"', uuid4(), cfg.models)
    engine = Engine(cfg, sessions)
    try:
        runner = Supervisor(sessions, inference=engine)
        await asyncio.wait_for(runner.launch(owner, wf), 10)
    finally:
        await engine.http.aclose()
    async with sessions() as db:
        row = await db.get(Workflow, wf)
        assert row and row.tokens_reserved == 0
    return row, await calls(sessions, wf)


@pytest.mark.parametrize("case", ["budget", "timeout", "fallback", "invalid", "unknown", "overrun"])
async def test_failure_accounting(
    app: FastAPI, settings: Settings, case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    count = 0

    async def scripted(self: FixtureAdapter, request: InferenceRequest) -> InferenceResponse:
        nonlocal count
        count += 1
        if case == "timeout":
            await asyncio.sleep(0.5)
        if case == "fallback" and count == 1:
            raise ProviderError("PROVIDER_UNAVAILABLE")
        return InferenceResponse(
            provider="fixture",
            mode="deterministic-test",
            text="malformed" if case == "invalid" else '{"value":"ledger-reader"}',
            input_tokens=None if case == "unknown" else 10,
            output_tokens=200 if case == "overrun" else 5,
        )

    monkeypatch.setattr(FixtureAdapter, "generate", scripted)
    cfg = configured(
        settings, (FIXTURE,) if case == "timeout" else (FIXTURE, SECOND), inference_timeout=0.05
    )
    row, records = await single(cfg, app.state.resources.sessions, 1 if case == "budget" else 16384)
    assert sum(x.charged for x in records) == row.tokens_used
    match case:
        case "budget":
            assert count == 0 and row.error_code == "TOKEN_BUDGET" and row.tokens_used == 0
        case "fallback":
            assert row.state == "COMPLETED" and count == 2
            assert [r.model for r in records] == [FIXTURE.name, SECOND.name]
            assert records[0].usage == "conservative" and records[1].charged == 15
            assert records[1].routing[FIXTURE.name] == "already_tried"
        case "invalid":
            assert count == 1 and row.error_code == "INVALID_RESPONSE" and row.tokens_used == 15
        case "timeout" | "overrun" | "unknown":
            assert count == 1 and row.tokens_used == 2144 and records[0].usage == "conservative"
            assert (
                row.error_code
                == {"timeout": "PROVIDER_TIMEOUT", "overrun": "USAGE_OVERRUN", "unknown": None}[
                    case
                ]
            )


async def test_two_processes_share_one_generation_slot(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    active = peak = 0
    original = FixtureAdapter.generate

    async def observe(self: FixtureAdapter, request: InferenceRequest) -> InferenceResponse:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0.12)
            return await original(self, request)
        finally:
            active -= 1

    monkeypatch.setattr(FixtureAdapter, "generate", observe)
    async with asyncio.timeout(40), cluster(configured(settings)) as lab:
        await asyncio.gather(lab.spawn(standalone=True), lab.spawn(standalone=True))
        wf = await lab.submit()
        results = await lab.results(wf)
        records = await calls(lab.sessions, wf)
        assert peak == 1 and len(results) == 6 and len(records) == 3
        assert (
            len(
                {
                    attempt.worker_id
                    for node, attempt, _ in results
                    if node.node_key in ("architecture", "performance", "dependencies")
                }
            )
            == 2
        )
        assert all(r.usage == "simulated" and r.state == "SUCCEEDED" for r in records)


@pytest.mark.parametrize("lost", [False, True])
async def test_revocation_during_generation(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, lost: bool
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    original = FixtureAdapter.generate

    async def hold(self: FixtureAdapter, request: InferenceRequest) -> InferenceResponse:
        entered.set()
        await release.wait()
        return await original(self, request)

    monkeypatch.setattr(FixtureAdapter, "generate", hold)
    async with asyncio.timeout(40), cluster(configured(settings)) as lab:
        worker = await lab.spawn(standalone=True)
        wf = await lab.submit()
        try:
            await asyncio.wait_for(entered.wait(), 10)
            async with lab.sessions() as db:
                row = await db.get(Workflow, wf)
                assert row and row.tokens_reserved == 2144 and row.tokens_used == 0
            if lost:
                await worker.kill()
                await lab.state(worker, "STALE")
                async with asyncio.timeout(6):
                    while True:
                        if (await calls(lab.sessions, wf))[0].state == "REVOKED":
                            break
                        await asyncio.sleep(0.05)
            else:
                await lab.cancel(wf)
                await lab.terminal(wf, "CANCELLED")
        finally:
            release.set()
        first = (await calls(lab.sessions, wf))[0]
        assert first.state == "REVOKED" and first.charged == 2144 and not first.output_digest
        async with lab.sessions() as db:
            after = await db.get(Workflow, wf)
            assert (
                after
                and after.tokens_reserved == 0
                and after.tokens_used == 2144
                and after.context_revision == 1
            )
            assert not await db.scalar(
                select(InferenceCache).where(InferenceCache.owner_id == after.owner_id)
            )
        if lost:
            await lab.spawn(standalone=True)
            results = await lab.results(wf)
            assert len(results) == 7
            records = await calls(lab.sessions, wf)
            assert len(records) == 4 and all(r.cache_status != "HIT" for r in records)
            assert (await lab.terminal(wf)).tokens_used == sum(r.charged for r in records)
        else:
            await lab.empty()
