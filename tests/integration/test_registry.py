from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from .support import client_for, sign_in


def agent(name: str, priority: int = 0, extra: bool = False) -> dict[str, Any]:
    skills = ["analysis.text"]
    if extra:
        skills.append("repository.inventory")
    return {
        "name": name,
        "role": "analysis",
        "config": {"priority": priority},
        "capabilities": [{"capability": s} for s in skills],
        "tool_grants": ["fixture.read"],
    }


async def test_version_activation_and_pagination(client: AsyncClient) -> None:
    await sign_in(client)
    body = agent("Reader")
    created = await client.post("agents", json=body)
    assert created.status_code == 201 and not created.json()["builtin"]
    assert (await client.post("agents", json=body)).status_code == 409
    path = "agents/" + created.json()["id"]
    assert (await client.get(path)).json() == created.json()
    assert (await client.get(path + "/capabilities")).json()["capabilities"] == created.json()[
        "capabilities"
    ]
    assert (await client.patch(path, json={"enabled": False})).status_code == 428
    headers = {"If-Match": created.headers["etag"]}
    change = await client.patch(path, headers=headers, json={"enabled": False})
    assert change.status_code == 201 and change.json()["version"] == 2
    assert (await client.patch(path, headers=headers, json={"enabled": True})).status_code == 412
    assert not (await client.get(path)).json()["current"]
    assert (await client.get("agents?capability=analysis.text")).json()["items"] == []
    assert (
        await client.post("agents/discover", json={"required": ["analysis.text"]})
    ).status_code == 404
    replacement = await client.patch(
        "agents/" + change.json()["id"],
        headers={"If-Match": change.headers["etag"]},
        json={"enabled": True, "config": {"priority": 12}},
    )
    assert replacement.json()["config"]["priority"] == 12
    await client.post("agents", json=agent("Another"))
    page = (await client.get("agents?limit=1")).json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    assert (await client.get("agents", params={"cursor": page["next_cursor"]})).json()["items"] == [
        replacement.json()
    ]


async def test_rank_and_availability(client: AsyncClient) -> None:
    await sign_in(client)
    query = {
        "required": ["analysis.text"],
        "optional": ["repository.inventory"],
        "tools": ["fixture.read"],
    }
    primary = (await client.post("agents", json=agent("Primary", 80))).json()
    assert (await client.post("agents/discover", json=query)).json()["agent_id"] == primary["id"]
    ids = []
    for name in ("B", "A"):
        ids.append((await client.post("agents", json=agent(name, 10, True))).json()["id"])
    await client.post(
        "agents",
        json={**agent("offline", extra=True), "config": {"available": False, "priority": 100}},
    )
    result = (await client.post("agents/discover", json=query)).json()
    assert result["agent_id"] == min(ids)
    assert result["matched_optional"] == ["repository.inventory"]
    for missing in (
        {"required": ["evidence.verify"]},
        {"required": ["analysis.text"], "scope": "metadata"},
    ):
        assert (await client.post("agents/discover", json=missing)).json()["error"][
            "code"
        ] == "NO_ELIGIBLE_AGENT"
    assert (await client.post("agents/discover", json={"required": ["analysis.text"]})).json()[
        "agent_id"
    ] == primary["id"]


async def test_foreign_and_unauthenticated_agents(app: FastAPI, client: AsyncClient) -> None:
    await sign_in(client)
    created = await client.post("agents", json=agent("Private"))
    path = "agents/" + created.json()["id"]
    async with client_for(app) as other:
        assert (await other.get("agents")).status_code == 401
        await sign_in(other)
        assert (await other.get("agents")).json()["items"] == []
        for endpoint in (path, path + "/capabilities"):
            assert (await other.get(endpoint)).status_code == 404
        assert (
            await other.patch(path, json={"enabled": False}, headers={"If-Match": '"1"'})
        ).status_code == 404
        assert (
            await other.post("agents/discover", json={"required": ["analysis.text"]})
        ).status_code == 404
    del client.headers["X-CSRF-Token"]
    assert (await client.post("agents", json=agent("New"))).status_code == 403
    assert (
        await client.patch(path, json={"enabled": False}, headers={"If-Match": '"1"'})
    ).status_code == 403


@pytest.mark.parametrize(
    "change",
    [
        {"tool_grants": ["shell"]},
        {"capabilities": [{"capability": "evidence.verify"}]},
        {"builtin": True},
        {"config": {"entrypoint": "untrusted"}},
        {"capabilities": [{"capability": "analysis.text"}] * 2},
    ],
)
async def test_no_privilege_escalation(client: AsyncClient, change: dict[str, Any]) -> None:
    await sign_in(client)
    assert (await client.post("agents", json={**agent("New"), **change})).status_code == 422


async def test_discovery_requires_every_skill_and_grant(client: AsyncClient) -> None:
    await sign_in(client)
    await client.post("agents", json=agent("Partial"))
    await client.post("agents", json={**agent("No reader", extra=True), "tool_grants": []})
    needs = {"required": ["repository.inventory", "analysis.text"], "tools": ["fixture.read"]}
    assert (await client.post("agents/discover", json=needs)).status_code == 404
    eligible = (await client.post("agents", json=agent("Complete", extra=True))).json()
    found = (await client.post("agents/discover", json=needs)).json()
    assert found["agent_id"] == eligible["id"] and found["required"] == needs["required"]
