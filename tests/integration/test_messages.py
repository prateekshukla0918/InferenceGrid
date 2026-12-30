import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from inferencegrid.agents.bus import LocalBus
from inferencegrid.agents.catalog import Role
from inferencegrid.agents.context import Bounds, Workspace
from inferencegrid.errors import ServiceError
from inferencegrid.persistence.models import AgentMessage, ExecutionEvent
from inferencegrid.protocols.agents import Envelope
from sqlalchemy import func, select

from .interactions import context_update, setup
from .support import client_for, sign_in
from .test_drafts import create


async def test_deduplicated_exchange_and_conflict(client: AsyncClient, app: FastAPI) -> None:
    seed = await setup(app, client)
    root = seed.root()
    actor = seed.grant.planner
    async with seed.sessions.begin() as db:
        bus = LocalBus(seed.workspace(db))
        first = await bus.submit(actor, root)
        same = await bus.submit(actor, Envelope.model_validate_json(root.model_dump_json()))
        assert not first.replayed and same.replayed and same.sequence == first.sequence
        with pytest.raises(ServiceError, match="MESSAGE_CONFLICT"):
            await bus.submit(actor, root.model_copy(update={"correlation_id": uuid4()}))
        update = context_update(root)
        await bus.submit(actor, update)
        assert (await bus.submit(actor, update)).replayed
    async with seed.sessions.begin() as db:
        space = seed.workspace(db)
        assert (await space.read(actor, root.task_id)).revision == 1
        for model in (AgentMessage, ExecutionEvent):
            count = await db.scalar(
                select(func.count()).select_from(model).where(model.workflow_id == seed.workflow)
            )
            assert count == (2 if model is AgentMessage else 3)


async def test_invalid_identity_and_deadlines(app: FastAPI, client: AsyncClient) -> None:
    seed = await setup(app, client)
    root = seed.root()
    actor = seed.grant.planner
    unknown = uuid4()
    now = datetime.now(UTC)
    async with seed.sessions.begin() as db:
        bus = LocalBus(seed.workspace(db))
        invalid: list[tuple[UUID, dict[str, object]]] = [
            (unknown, {}),
            (unknown, {"sender_agent_id": unknown}),
            (actor, {"recipient_agent_id": unknown}),
            (actor, {"workflow_id": uuid4()}),
            (actor, {"recipient_agent_id": seed.agents[Role.ANALYSIS]}),
            (actor, {"protocol_version": "3"}),
            (
                actor,
                {"created_at": now - timedelta(seconds=5), "deadline": now - timedelta(seconds=2)},
            ),
        ]
        for sender, change in invalid:
            with pytest.raises(ServiceError):
                await bus.submit(sender, root.model_copy(update=change))
        await bus.submit(actor, root)
        with pytest.raises(ServiceError, match="INVALID_EXCHANGE"):
            await bus.submit(
                actor, context_update(root).model_copy(update={"causation_id": uuid4()})
            )
        with pytest.raises(ServiceError, match="AGENT_DENIED"):
            await bus.workspace.read(unknown, root.task_id)
        with pytest.raises(ServiceError, match="CONTEXT_MISSING"):
            await bus.workspace.read(actor, uuid4())


async def test_racing_context_updates_and_history(app: FastAPI, client: AsyncClient) -> None:
    seed = await setup(app, client)
    root = seed.root()
    actor = seed.grant.planner
    async with seed.sessions.begin() as db:
        await LocalBus(seed.workspace(db)).submit(actor, root)
    barrier = asyncio.Barrier(2)

    async def writer() -> str:
        async with seed.sessions.begin() as db:
            space = seed.workspace(db)
            assert (await space.workflow()).context_revision == 0
            await barrier.wait()
            try:
                await LocalBus(space).submit(actor, context_update(root))
                return "ok"
            except ServiceError as exc:
                return exc.code

    assert sorted(await asyncio.gather(writer(), writer())) == ["STALE_CONTEXT", "ok"]
    base = f"workflows/{seed.workflow}"
    history = (await client.get(base + "/messages?limit=1")).json()
    assert len(history["items"]) == 1 and "payload" not in history["items"][0]
    second = (await client.get(base + "/messages", params={"after": history["next_after"]})).json()
    assert second["items"][0]["causation_id"] == str(root.message_id)
    item = (await client.get(base + "/context/" + str(root.task_id))).json()
    snapshot = (await client.get(base + "/context")).json()
    assert snapshot["revision"] == 1 and item == snapshot["entries"][str(root.task_id)]
    assert item["agent_id"] == str(actor) and item["updated_at"]
    another = UUID((await create(client)).json()["id"])
    assert (await client.get(f"workflows/{another}/messages")).json()["items"] == []
    assert (await client.get(f"workflows/{another}/context/{root.task_id}")).status_code == 404
    async with seed.sessions.begin() as db:
        with pytest.raises(ServiceError, match="AGENT_DENIED"):
            await LocalBus(Workspace(db, seed.owner, another)).submit(actor, root)
        with pytest.raises(ServiceError, match="AGENT_DENIED"):
            await seed.workspace(db).read(seed.agents[Role.VERIFIER], root.task_id)
        with pytest.raises(ServiceError, match="NOT_FOUND"):
            await Workspace(db, uuid4(), seed.workflow).workflow()
    async with client_for(app) as other:
        for authenticated in (False, True):
            if authenticated:
                await sign_in(other)
            for suffix in ("/messages", "/context", f"/context/{root.task_id}"):
                assert (await other.get(base + suffix)).status_code == (
                    404 if authenticated else 401
                )
    assert (await client.delete(base, headers={"If-Match": '"1"'})).status_code == 204


async def test_stale_membership_rejected(app: FastAPI, client: AsyncClient) -> None:
    seed = await setup(app, client)
    planner = seed.grant.planner
    assert (
        await client.patch(
            f"agents/{planner}", headers={"If-Match": '"1"'}, json={"enabled": False}
        )
    ).status_code == 201
    async with seed.sessions.begin() as db:
        with pytest.raises(ServiceError, match="AGENT_UNAVAILABLE"):
            await LocalBus(seed.workspace(db)).submit(planner, seed.root())


async def test_message_limit_survives_reconnect(app: FastAPI, client: AsyncClient) -> None:
    seed = await setup(app, client, bounds=Bounds(max_messages=1))
    root = seed.root()
    async with seed.sessions.begin() as db:
        await LocalBus(seed.workspace(db)).submit(seed.grant.planner, root)
    async with seed.sessions.begin() as db:
        with pytest.raises(ServiceError, match="MESSAGE_LIMIT"):
            await LocalBus(seed.workspace(db)).submit(seed.grant.planner, context_update(root))
