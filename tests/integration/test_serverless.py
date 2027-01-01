"""Independent function instances, real PostgreSQL, no external inference or billing."""

import asyncio
import json
from uuid import uuid4

import httpx
import pytest
from inferencegrid.config import Settings
from inferencegrid.persistence.database import make_engine
from inferencegrid.persistence.models import Base
from pydantic import SecretStr
from sqlalchemy.schema import CreateSchema, DropSchema

from apps.api import factory

from .support import client_for
from .test_execution_api import body, headers, new


@pytest.mark.parametrize("scenario", ["success", "cancel", "quota"])
async def test_hosted(settings: Settings, monkeypatch: pytest.MonkeyPatch, scenario: str) -> None:
    cfg = settings.model_copy(
        update={"execution_backend": "serverless", "groq_key": SecretStr("fake")}
    )
    schema = "hosted_" + uuid4().hex
    engine = make_engine(cfg).execution_options(schema_translate_map={None: schema})
    async with engine.begin() as db:
        await db.execute(CreateSchema(schema))
        await db.run_sync(Base.metadata.create_all)
    monkeypatch.setattr(factory, "make_engine", lambda cfg: engine)
    first, second = factory.create_app(cfg), factory.create_app(cfg)
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def generate(req: httpx.Request) -> httpx.Response:
        payload = json.loads(req.content)
        assert req.url.host == "api.groq.com" and req.headers["authorization"] == "Bearer fake"
        assert payload["response_format"]["json_schema"]["strict"]
        prompt = payload["messages"][0]["content"]
        calls.append(prompt)
        entered.set()
        await release.wait()
        if scenario == "quota":
            return httpx.Response(429)
        value = (
            "ledger-reader"
            if "component =" in prompt
            else "17"
            if "digits only" in prompt
            else "Measure latency."
        )
        return httpx.Response(
            200,
            json={
                "model": "openai/gpt-oss-20b",
                "choices": [
                    {"finish_reason": "stop", "message": {"content": json.dumps({"value": value})}}
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 155},
            },
        )

    try:
        async with (
            first.router.lifespan_context(first),
            second.router.lifespan_context(second),
            client_for(first) as client,
            client_for(second) as peer,
        ):
            for instance in (first, second):
                inference = instance.state.resources.inference
                await inference.http.aclose()
                inference.http = httpx.AsyncClient(transport=httpx.MockTransport(generate))
            draft = await body(client)
            peer.cookies.update(client.cookies)
            peer.headers.update(client.headers)
            assert (await client.post("workflows/validate", json=draft)).status_code == 422
            draft.update(
                provider_mode="groq",
                limits=dict(timeout_seconds=60, concurrency=1, token_budget=7200),
            )
            path = await new(client, draft)
            assert (await client.post(path + "/start", headers=headers())).status_code == 202
            assert not calls
            runner = asyncio.create_task(client.post(path + "/execute"))
            try:
                await asyncio.wait_for(entered.wait(), 5)
                assert (await peer.get(path)).json()["state"] == "RUNNING"
                assert (await peer.post(path + "/execute")).json() == {"claimed": False}
                assert (await peer.get(path + "/events")).json()["high_watermark"] > 2
                if scenario == "cancel":
                    assert (await peer.post(path + "/cancel")).json()["state"] == "CANCELLED"
            finally:
                release.set()
                response = await runner
            assert response.json() == {"claimed": True}
            row = (await peer.get(path)).json()
            assert row["tokens_reserved"] == 0
            assert len(calls) == (3 if scenario == "success" else 1)
            if scenario == "success":
                assert row["state"] == "COMPLETED" and row["tokens_used"] == 825
                result = (await peer.get(path + "/results")).json()
                assert len(result["report"]["verified"]) == 2
                assert len(result["tasks"]) == 6
            elif scenario == "cancel":
                assert row["state"] == "CANCELLED" and row["tokens_used"] == 2304
            else:
                assert row["state"] == "FAILED" and row["error_code"] == "PROVIDER_QUOTA"
            other = await new(peer, draft)
            denial = await peer.post(other + "/start", headers=headers())
            assert denial.status_code == 429
            assert denial.json()["error"]["code"] == (
                "HOSTED_QUOTA" if scenario == "quota" else "HOSTED_INTERVAL"
            )
    finally:
        async with engine.begin() as db:
            await db.execute(DropSchema(schema, cascade=True))
        await engine.dispose()
