import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from inferencegrid.config import Settings
from inferencegrid.persistence.models import ExecutionEvent
from sqlalchemy import select

from apps.api.dependencies import Resources
from apps.api.factory import create_app

from .support import client_for, sign_in


def draft(name: str = "Inventory") -> dict[str, Any]:
    return {
        "name": name,
        "provider_mode": "test",
        "graph": {
            "nodes": [
                {
                    "key": "scan",
                    "agent_id": str(uuid4()),
                    "capability": "repository.inventory",
                    "priority": 20,
                    "input": {"snapshot_id": "sample-v1"},
                }
            ],
            "edges": [],
        },
    }


async def create(client: AsyncClient, name: str = "Inventory") -> Response:
    response = await client.post(
        "workflows", json=draft(name), headers={"Idempotency-Key": uuid4().hex}
    )
    assert response.status_code == 201, response.text
    return response


async def test_revision_guards_history_and_delete(client: AsyncClient, app: FastAPI) -> None:
    await sign_in(client)
    result = await create(client)
    path = "workflows/" + result.json()["id"]
    assert result.headers["location"].endswith(path)
    assert result.json()["state"] == "CREATED"
    assert result.headers["etag"] == '"1"'
    assert (await client.get(path)).json() == result.json()
    patch = {"name": "Revised"}
    assert (await client.patch(path, json=patch)).status_code == 428
    headers = {"If-Match": result.headers["etag"]}
    change = await client.patch(path, json=patch, headers=headers)
    assert change.status_code == 200 and change.json()["name"] == "Revised"
    assert change.json()["revision"] == change.json()["event_seq"] == 2
    assert change.json()["state"] == "CREATED"
    assert (await client.patch(path, json=patch, headers=headers)).status_code == 412
    assert (await client.delete(path, headers=headers)).status_code == 412
    services: Resources = app.state.resources
    async with services.sessions() as db:
        events = list(
            await db.scalars(
                select(ExecutionEvent)
                .where(ExecutionEvent.workflow_id == UUID(result.json()["id"]))
                .order_by(ExecutionEvent.seq)
            )
        )
        assert [event.kind for event in events] == ["workflow.created", "workflow.updated"]
        assert str(events[1].correlation_id) == change.headers["x-correlation-id"]
    assert (
        await client.delete(path, headers={"If-Match": change.headers["etag"]})
    ).status_code == 204
    assert (await client.get(path)).status_code == 404


async def test_idempotency_and_concurrent_writes(client: AsyncClient) -> None:
    await sign_in(client)
    body = draft()
    headers = {"Idempotency-Key": "create-1"}
    results = await asyncio.gather(
        *(client.post("workflows", headers=headers, json=body) for _ in range(2))
    )
    assert sorted(r.status_code for r in results) == [200, 201]
    assert results[0].json() == results[1].json()
    conflict = await client.post("workflows", headers=headers, json=draft("different"))
    assert conflict.status_code == 409
    path = "workflows/" + results[0].json()["id"]
    updates = await asyncio.gather(
        *(
            client.patch(path, headers={"If-Match": '"1"'}, json={"name": name})
            for name in ("a", "b")
        )
    )
    assert sorted(r.status_code for r in updates) == [200, 412]
    replay = await client.post("workflows", headers=headers, json=body)
    assert replay.json()["revision"] == 2 and replay.json()["event_seq"] == 2


async def test_owner_scope_and_cursor_binding(app: FastAPI, client: AsyncClient) -> None:
    await sign_in(client)
    rows = [await create(client, str(i)) for i in range(3)]
    first = (await client.get("workflows?limit=2")).json()
    assert [item["name"] for item in first["items"]] == ["2", "1"]
    params = {"limit": 2, "cursor": first["next_cursor"]}
    page = (await client.get("workflows", params=params)).json()
    assert page["next_cursor"] is None
    assert [item["name"] for item in page["items"]] == ["0"]
    assert (await client.get("workflows", params={**params, "state": "CREATED"})).status_code == 400
    assert (await client.get("workflows?limit=101")).status_code == 422
    assert (await client.get("workflows?cursor=bad")).status_code == 400
    path = "workflows/" + rows[0].json()["id"]
    async with client_for(app) as other:
        await sign_in(other)
        assert (await other.get("workflows")).json()["items"] == []
        assert (await other.get("workflows", params=params)).status_code == 400
        for method, body in [("GET", None), ("PATCH", {"name": "foreign"}), ("DELETE", None)]:
            response = await other.request(method, path, json=body, headers={"If-Match": '"1"'})
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "NOT_FOUND"
    assert (await client.get(path)).json() == rows[0].json()
    assert (await client.get(f"workflows/{uuid4()}")).status_code == 404


async def test_persists_across_lifespans(settings: Settings) -> None:
    first = create_app(settings)
    async with first.router.lifespan_context(first), client_for(first) as client:
        body = await sign_in(client)
        original = await create(client)
    second = create_app(settings)
    async with second.router.lifespan_context(second), client_for(second) as fresh:
        assert (await fresh.post("auth/login", json=body)).status_code == 200
        restored = await fresh.get("workflows/" + original.json()["id"])
        assert restored.json() == original.json()


@pytest.mark.parametrize(
    "invalid",
    [
        {"name": "  "},
        {"owner_id": str(uuid4())},
        {"state": "COMPLETED"},
        {"limits": {"token_budget": 20000}},
        {"graph": {"nodes": [], "edges": []}},
    ],
)
async def test_invalid_drafts(client: AsyncClient, invalid: dict[str, Any]) -> None:
    await sign_in(client)
    bad = await client.post(
        "workflows", json={**draft(), **invalid}, headers={"Idempotency-Key": "test"}
    )
    assert bad.status_code == 422
    assert (await client.get("workflows")).json()["items"] == []


async def test_mutation_preconditions(client: AsyncClient) -> None:
    await sign_in(client)
    assert (await client.post("workflows", json=draft())).status_code == 422
    del client.headers["x-csrf-token"]
    denied = await client.post("workflows", json=draft(), headers={"Idempotency-Key": "csrf"})
    assert denied.status_code == 403
