import json

import pytest
from httpx import AsyncClient
from inferencegrid.config import Settings
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedError, InvalidStatus
from websockets.typing import Origin

from apps.api.factory import create_app
from apps.demos.lab import cluster

from .support import ORIGIN, client_for, sign_in
from .test_execution_api import body, done, headers, new


async def test_overview_owner_counts(settings: Settings) -> None:
    app = create_app(settings)
    async with app.router.lifespan_context(app), client_for(app) as first, client_for(app) as other:
        assert (await first.get("overview")).status_code == 401
        path = await new(first, await body(first))
        assert (await first.post(path + "/start", headers=headers())).status_code == 202
        await done(app)
        view = (await first.get("overview")).raise_for_status().json()
        assert view["tasks"] == {"SUCCEEDED": 6} and view["workflows"] == {"COMPLETED": 1}
        assert sum(view["daily_starts"].values()) == 1 and view["calls"] == 0
        await sign_in(other)
        assert (await other.get("overview")).json()["workflows"] == {}


async def test_stream_ownership_cursor_and_revocation(settings: Settings) -> None:
    async with (
        cluster(settings) as lab,
        AsyncClient(base_url=lab.url + "/api/v1/", headers={"origin": ORIGIN}) as client,
    ):
        path = await new(client, await body(client))
        url = lab.url.replace("http://", "ws://") + "/api/v1/" + path + "/stream"

        def stream(cursor: str = "", origin: str = ORIGIN) -> connect:
            return connect(
                url + cursor,
                origin=Origin(origin),
                additional_headers={
                    "Cookie": "ig_session=" + (client.cookies.get("ig_session") or "")
                },
                proxy=None,
            )

        with pytest.raises(InvalidStatus):
            async with stream(origin="https://example.org"):
                pytest.fail("Cross-origin stream accepted")
        async with stream() as socket:
            assert json.loads(await socket.recv()) == (await client.get(path + "/events")).json()
        assert (
            await client.patch(path, json={"name": "Edited"}, headers={"If-Match": '"1"'})
        ).status_code == 200
        async with stream("?after=1") as socket:
            assert [e["seq"] for e in json.loads(await socket.recv())["items"]] == [2]
            assert (await client.post("auth/logout")).status_code == 204
            with pytest.raises(ConnectionClosedError):
                for _ in range(5):
                    await socket.recv()
            assert socket.close_code == 4401
        with pytest.raises(InvalidStatus):
            async with stream():
                pytest.fail("Anonymous stream accepted")
        await sign_in(client)
        with pytest.raises(InvalidStatus):
            async with stream():
                pytest.fail("Foreign stream accepted")
