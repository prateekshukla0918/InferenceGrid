import asyncio
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from inferencegrid.config import Settings

from apps.api.factory import create_app

from .support import ORIGIN, client_for, credentials
from .test_execution_api import body


async def test_closed_signup_and_ambiguous_origin(settings: Settings, client: AsyncClient) -> None:
    cfg = settings.model_copy(update={"env": "production", "allow_registration": False})
    app = create_app(cfg)
    async with app.router.lifespan_context(app), client_for(app) as http:
        assert (await http.post("auth/register", json=credentials())).status_code == 403
        assert (await http.get("http://127.0.0.1:8000/openapi.json")).status_code == 404
    result = await client.post(
        "auth/login",
        json=credentials(),
        headers=[("Origin", ORIGIN), ("Origin", "https://example.org")],
    )
    assert result.status_code == 403


async def test_owner_write_and_session_limits(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("apps.api.throttle.monotonic", lambda: 600)
    draft = await body(client)
    for i in range(13):
        result = await client.post(
            "workflows", headers={"Idempotency-Key": uuid4().hex}, json=draft
        )
        assert result.status_code == (201 if i < 12 else 429)
    assert (await client.get("auth/me")).status_code == 200
    counts = app.state.resources.throttle.counts
    user = next(k for k in counts if k[0] == "user")
    counts[user] = 120
    assert (await client.get("auth/me")).status_code == 429
    assert (await client.post("auth/logout")).status_code == 204


async def test_stalled_request_body(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("apps.api.http.BODY_SECONDS", 0.01)

    async def slow() -> AsyncIterator[bytes]:
        yield b"{"
        await asyncio.sleep(1)

    result = await client.post("auth/register", content=slow())
    assert result.status_code == 408 and result.json()["error"]["code"] == "REQUEST_TIMEOUT"
