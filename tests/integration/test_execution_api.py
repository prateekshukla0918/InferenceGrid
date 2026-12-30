import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from inferencegrid.agents.catalog import PRIMARY, Role, allowed_tools
from inferencegrid.orchestration.demo import review
from inferencegrid.orchestration.exchange import Ticket
from inferencegrid.orchestration.runner import Supervisor

from .support import client_for, sign_in


async def body(client: AsyncClient) -> dict[str, Any]:
    await sign_in(client)
    ids = {}
    for role in Role:
        response = await client.post(
            "agents",
            json={
                "role": role.value,
                "name": role.value,
                "capabilities": [{"capability": PRIMARY[role].value}],
                "tool_grants": list(allowed_tools(role)),
            },
        )
        ids[role] = UUID(response.raise_for_status().json()["id"])
    return review(ids).model_dump(mode="json")


async def new(client: AsyncClient, draft: dict[str, Any]) -> str:
    created = await client.post("workflows", json=draft, headers={"Idempotency-Key": uuid4().hex})
    return "workflows/" + str(created.raise_for_status().json()["id"])


async def done(app: FastAPI) -> None:
    runner: Supervisor = app.state.resources.supervisor
    await asyncio.wait_for(asyncio.gather(*tuple(runner.jobs.values())), timeout=10)


def headers() -> dict[str, str]:
    return {"Idempotency-Key": uuid4().hex, "If-Match": '"1"'}


async def test_concurrent_start_snapshot_and_replay(app: FastAPI, client: AsyncClient) -> None:
    draft = await body(client)
    checked = await client.post("workflows/validate", json=draft)
    assert checked.status_code == 200 and checked.json()["ordered_keys"][-1] == "report"
    assert (await client.get("workflows")).json()["items"] == []
    path = await new(client, draft)
    start = path + "/start"
    key = headers()
    assert (await client.post(start, headers={"Idempotency-Key": "missing"})).status_code == 428
    assert (await client.post(start, headers={**key, "If-Match": '"2"'})).status_code == 412
    assert (await client.post(start, headers=key, json={"state": "COMPLETED"})).status_code == 422
    replies = await asyncio.gather(client.post(start, headers=key), client.post(start, headers=key))
    assert sorted(r.status_code for r in replies) == [200, 202]
    queued = next(r for r in replies if r.status_code == 202)
    assert queued.json()["state"] == "QUEUED"
    assert (await client.post(start, headers=headers())).status_code == 409
    assert (
        await client.patch(path, headers={"If-Match": queued.headers["etag"]}, json={"name": "bad"})
    ).status_code == 409
    assert (await client.delete(path, headers=key)).status_code == 409
    await done(app)
    status = (await client.get(path)).json()
    assert status["state"] == "COMPLETED" and status["counts_by_state"]["SUCCEEDED"] == 6
    assert status["graph"] == draft["graph"]
    assert (await client.post(start, headers=key)).json() == status
    assert (await client.post(path + "/cancel")).status_code == 409
    assert (await client.get("workflows?state=COMPLETED")).json()["items"][0]["id"] == status["id"]
    result = (await client.get(path + "/results")).json()
    assert result["complete"] and len(result["report"]["verified"]) == 2
    tasks = (await client.get(path + "/tasks?limit=2")).json()
    assert len(tasks["items"]) == 2
    rest = (await client.get(path + "/tasks", params={"after": tasks["next_after"]})).json()
    assert len(rest["items"]) == 4
    for node in tasks["items"] + rest["items"]:
        endpoint = path + "/tasks/" + node["id"]
        assert (await client.get(endpoint)).json() == node
        attempts = (await client.get(endpoint + "/attempts")).json()["items"]
        assert len(attempts) == 1 and attempts[0]["state"] == "SUCCEEDED"
    first = (await client.get(path + "/events?limit=3")).json()
    following = (
        await client.get(path + "/events", params={"after": first["next_after"], "limit": 100})
    ).json()
    assert following["items"][0]["seq"] == 4
    assert following["items"][-1]["seq"] == status["event_seq"] == first["high_watermark"]
    assert len((await client.get(path + "/events?topic=workflow.queued")).json()["items"]) == 1
    assert (await client.get(path + "/events?after=-1")).status_code == 422


async def test_foreign_and_cross_workflow_access(app: FastAPI, client: AsyncClient) -> None:
    draft = await body(client)
    path = await new(client, draft)
    other_path = await new(client, draft)
    assert (await client.post(path + "/start", headers=headers())).status_code == 202
    await done(app)
    node = (await client.get(path + "/tasks")).json()["items"][0]["id"]
    suffixes = ["/tasks", "/events", "/results", f"/tasks/{node}", f"/tasks/{node}/attempts"]
    for suffix in suffixes[-2:]:
        assert (await client.get(other_path + suffix)).status_code == 404
    async with client_for(app) as other:
        for expected in (401, 404):
            if expected == 404:
                await sign_in(other)
            for suffix in suffixes:
                assert (await other.get(path + suffix)).status_code == expected
            assert (
                await other.post(other_path + "/start", headers=headers())
            ).status_code == expected
            assert (await other.post(path + "/cancel")).status_code == expected
        assert (await other.post("workflows/validate", json=draft)).status_code == 422
    del client.headers["X-CSRF-Token"]
    for endpoint in ("/start", "/cancel"):
        assert (await client.post(other_path + endpoint, headers=headers())).status_code == 403
    assert (await client.post("workflows/validate", json=draft)).status_code == 403


@pytest.mark.parametrize("active", [True, False])
async def test_cancel_idempotent_and_terminal(
    app: FastAPI, client: AsyncClient, active: bool
) -> None:
    draft = await body(client)
    path = await new(client, draft)
    if active:
        entered = asyncio.Event()

        async def pause(t: Ticket) -> None:
            entered.set()
            await asyncio.Event().wait()

        app.state.resources.supervisor.before = pause
        assert (await client.post(path + "/start", headers=headers())).status_code == 202
        await asyncio.wait_for(entered.wait(), timeout=5)
    assert (await client.get(path + "/results")).status_code == 409
    first = await client.post(path + "/cancel")
    assert first.status_code == 202 and first.json()["state"] == "CANCELLING"
    await done(app)
    replay = await client.post(path + "/cancel")
    assert replay.status_code == 200 and replay.json()["state"] == "CANCELLED"
    assert (await client.post(path + "/start", headers=headers())).status_code == 409
    result = (await client.get(path + "/results")).json()
    assert not result["complete"] and result["report"] is None
    events = (await client.get(path + "/events?topic=workflow.cancellation_requested")).json()
    assert len(events["items"]) == 1


@pytest.mark.parametrize(
    "case", ["cycle", "skill", "source", "no-agent", "bad-input", "model", "duplicate", "budget"]
)
async def test_failed_admission_leaves_draft_unchanged(client: AsyncClient, case: str) -> None:
    draft = await body(client)
    graph = draft["graph"]
    if case == "cycle":
        graph["edges"].append({"parent": "report", "child": "plan"})
    elif case == "skill":
        graph["nodes"][0]["capability"] = "analysis.text"
    elif case == "source":
        graph["nodes"][1]["input"]["snapshot_id"] = "foreign"
    elif case == "no-agent":
        graph["nodes"][1]["agent_id"] = str(uuid4())
    elif case == "bad-input":
        graph["nodes"][2]["input"]["shell"] = "bad"
    elif case == "model":
        draft["provider_mode"] = "ollama"
    elif case == "duplicate":
        graph["nodes"][0]["input"]["expand"] = ["performance", "performance"]
    else:
        graph["nodes"].extend([{**graph["nodes"][1], "key": f"extra_{i}"} for i in range(12)])
    path = await new(client, draft)
    for response in (
        await client.post("workflows/validate", json=draft),
        await client.post(path + "/start", headers=headers()),
    ):
        assert response.status_code == 422
        assert response.json()["error"]["correlation_id"] == response.headers["x-correlation-id"]
    assert (await client.get(path)).json()["state"] == "CREATED"
    assert (await client.get(path + "/tasks")).json()["items"] == []
    assert (await client.get(path + "/events")).json()["high_watermark"] == 1


async def test_disconnected_analysis_and_diamond(app: FastAPI, client: AsyncClient) -> None:
    draft = await body(client)
    base = draft["graph"]["nodes"][1]
    draft["graph"] = {
        "nodes": [{**base, "key": k} for k in ("a", "b", "c", "d", "independent")],
        "edges": [
            {"parent": p, "child": c} for p, c in (("a", "b"), ("a", "c"), ("b", "d"), ("c", "d"))
        ],
    }
    path = await new(client, draft)
    assert (await client.post(path + "/start", headers=headers())).status_code == 202
    await done(app)
    result = (await client.get(path + "/results")).json()
    assert result["complete"] and result["report"] is None
    tasks = {t["node_key"]: t for t in result["tasks"]}
    assert len(tasks) == 5 and tasks["independent"]["dependencies"] == []
    assert set(tasks["d"]["dependencies"]) == {tasks["b"]["id"], tasks["c"]["id"]}
    assert all(t["attempts"] == 1 and t["state"] == "SUCCEEDED" for t in result["tasks"])


async def test_revocation_between_admission_and_claim(app: FastAPI, client: AsyncClient) -> None:
    draft = await body(client)
    path = await new(client, draft)
    waiting = asyncio.Event()
    release = asyncio.Event()

    async def pause(t: Ticket) -> None:
        if t.spec.role == Role.PLANNER:
            waiting.set()
            await release.wait()

    app.state.resources.supervisor.before = pause
    assert (await client.post(path + "/start", headers=headers())).status_code == 202
    await asyncio.wait_for(waiting.wait(), timeout=5)
    identifier = draft["graph"]["nodes"][1]["agent_id"]
    response = await client.patch(
        "agents/" + identifier, headers={"If-Match": '"1"'}, json={"enabled": False}
    )
    release.set()
    assert response.status_code == 201
    await done(app)
    result = (await client.get(path + "/results")).json()
    assert result["state"] == "FAILED" and result["report"] is None
    assert any(t["error_code"] == "NO_ELIGIBLE_AGENT" for t in result["tasks"])
    assert (await client.get(path + "/context")).json()["revision"] == 1
