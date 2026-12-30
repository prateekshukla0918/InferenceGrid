import asyncio
import json
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from inferencegrid.config import Settings
from pydantic import SecretStr

from apps.api.factory import create_app

from .support import client_for, credentials


async def test_health_and_openapi(client: AsyncClient) -> None:
    for path in ("health/live", "health/ready"):
        assert (await client.get(path)).status_code == 200
    spec = await client.get("http://127.0.0.1:8000/openapi.json")
    assert spec.status_code == 200
    assert "/api/v1/auth/login" in spec.json()["paths"]
    # Phase 3 admits one authenticated start operation. No other execution
    # entry points or private scheduler controls belong in the public spec.
    paths = spec.json()["paths"]
    start = "/api/v1/workflows/{workflow_id}/start"
    assert set(paths[start]) == {"post"}
    assert paths[start]["post"]["security"] and "202" in paths[start]["post"]["responses"]
    assert not any("start" in path for path in paths if path != start)
    assert not any("/internal/" in path for path in paths)


async def test_dependency_outage_is_bounded_and_redacted(settings: Settings) -> None:
    unreachable = settings.model_copy(
        update={
            "database_url": SecretStr("postgresql+psycopg://127.0.0.1:1/inferencegrid_test"),
            "readiness_seconds": 0.25,
        }
    )
    instance = create_app(unreachable)
    async with instance.router.lifespan_context(instance), client_for(instance) as client:
        async with asyncio.timeout(2):
            failure = await client.get("health/ready")
        assert failure.status_code == 503
        assert failure.json()["error"]["retryable"]
        assert "127.0.0.1" not in failure.text
        assert (await client.get("health/live")).status_code == 200
        login = await client.post("auth/login", json=credentials())
        assert login.status_code == 503
        assert "psycopg" not in login.text


async def test_logging_redaction_and_correlation(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    instance = create_app(settings)
    cid = str(uuid4())
    secret = uuid4().hex
    async with instance.router.lifespan_context(instance), client_for(instance) as client:
        error = await client.post(
            "auth/register?private=" + secret,
            headers={"X-Correlation-ID": cid},
            json={"password": secret, "email": secret},
        )
        assert error.status_code == 422 and secret not in error.text
        assert error.json()["error"]["correlation_id"] == cid == error.headers["x-correlation-id"]
        missing = await client.get("private/" + secret, headers={"X-Correlation-ID": secret})
        assert missing.status_code == 404 and UUID(missing.headers["x-correlation-id"])
    output = capsys.readouterr()
    assert secret not in output.out + output.err
    records = [json.loads(line) for line in output.out.splitlines()]
    assert len(records) == 2
    record = records[0]
    assert record["correlation_id"] == cid and record["status"] == 422
    assert record["method"] == "POST" and record["route"].endswith("/auth/register")
    assert record["duration_ms"] >= 0 and record["severity"] == "WARNING"


async def test_body_boundary_and_unexpected_error(settings: Settings) -> None:
    instance = create_app(settings)

    @instance.get("/api/v1/fault")
    async def fault() -> None:
        raise RuntimeError("private message")

    async with instance.router.lifespan_context(instance), client_for(instance) as client:
        malformed = await client.post(
            "auth/login", content="{", headers={"content-type": "application/json"}
        )
        assert malformed.status_code == 400
        too_large = await client.post("auth/login", content=b"a" * 262145)
        assert too_large.status_code == 413
        error = await client.get("fault")
        assert error.status_code == 500 and "private message" not in error.text
        for response in (malformed, too_large, error):
            details = response.json()["error"]
            assert set(details) == {"code", "message", "fields", "retryable", "correlation_id"}
            assert response.headers["x-correlation-id"] == details["correlation_id"]
