import asyncio

import pytest
from inferencegrid.config import Settings
from inferencegrid.inference.provider import (
    FixtureAdapter,
    InferenceRequest,
    InferenceResponse,
    ProviderError,
)
from inferencegrid.orchestration.retry import RetryPolicy

from apps.api.factory import create_app
from apps.demos.lab import cluster

from .support import client_for
from .test_execution_api import body, done, headers, new
from .test_inference import calls, configured


def unavailable_once(monkeypatch: pytest.MonkeyPatch) -> None:
    original = FixtureAdapter.generate
    failed = False

    async def generate(self: FixtureAdapter, req: InferenceRequest) -> InferenceResponse:
        nonlocal failed
        if not failed:
            failed = True
            raise ProviderError("PROVIDER_UNAVAILABLE")
        return await original(self, req)

    monkeypatch.setattr(FixtureAdapter, "generate", generate)


FAST = RetryPolicy(max_attempts=2, max_delay_seconds=0.08)


async def test_retry_releases_join_once_and_reconciles_usage(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    unavailable_once(monkeypatch)
    app = create_app(configured(settings, retry=FAST))
    async with app.router.lifespan_context(app), client_for(app) as client:
        path = await new(client, await body(client))
        assert (await client.post(path + "/start", headers=headers())).status_code == 202
        await done(app)
        status = (await client.get(path)).json()
        assert status["state"] == "COMPLETED" and status["tokens_reserved"] == 0
        assert status["counts_by_state"]["SUCCEEDED"] == 6
        ledger = (await client.get(path + "/inference")).json()
        assert len(ledger) == 4 and ledger[0]["charged"] == 2144
        assert status["tokens_used"] == sum(c["charged"] for c in ledger)
        events = (await client.get(path + "/events?limit=100")).json()["items"]
        assert [e["kind"] for e in events if e["kind"].startswith("retry.")] == [
            "retry.scheduled",
            "retry.started",
        ]
        assert (
            sum(e["kind"] == "task.ready" and e["data"]["node_key"] == "verify" for e in events)
            == 1
        )
        attempts = (await client.get(path + "/tasks/" + ledger[0]["task_id"] + "/attempts")).json()[
            "items"
        ]
        assert [a["state"] for a in attempts] == ["FAILED", "SUCCEEDED"]


async def test_retry_creates_one_new_dispatch(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    unavailable_once(monkeypatch)
    async with asyncio.timeout(35), cluster(configured(settings, retry=FAST)) as lab:
        await lab.spawn(standalone=True)
        wf = await lab.submit()
        results = await lab.results(wf)
        assert len(results) == 7
        ledger = await calls(lab.sessions, wf)
        assert len(ledger) == 4 and ledger[0].charged == 2144
        assert sum(c.charged for c in ledger) == (await lab.terminal(wf)).tokens_used
        first = next(a for _, a, _ in results if a.id == ledger[0].attempt_id)
        assert first.state == "FAILED" and first.failure_class == "transient"
        assert first.stop_reason is None
        retry = next(a for _, a, _ in results if a.generation == 2)
        assert retry.task_id == first.task_id and retry.dispatch_id != first.dispatch_id
        assert first.finished_at and retry.started_at > first.finished_at
