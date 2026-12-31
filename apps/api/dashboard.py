"""Owner projections over the same rows used by REST execution history."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from inferencegrid.authentication import resolve_user
from inferencegrid.errors import ServiceError
from inferencegrid.orchestration.drafts import Drafts
from inferencegrid.persistence.models import InferenceCall, Workflow, WorkflowTask
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from .auth import COOKIE, Owner
from .dependencies import Database, Resources, Services
from .execution import After, Events, events

router = APIRouter(tags=["dashboard"])


class Overview(BaseModel):
    backend: str
    workflows: dict[str, int]
    tasks: dict[str, int]
    calls: int
    hits: int
    charged: int
    daily_starts: dict[str, int]


@router.get("/overview")
async def overview(owner: Owner, db: Database, services: Services) -> Overview:
    async def counts(model: type[Workflow] | type[WorkflowTask]) -> dict[str, int]:
        rows = await db.execute(
            select(model.state, func.count())
            .where(model.owner_id == owner.id)
            .group_by(model.state)
        )
        return {state: count for state, count in rows}

    calls, hits, charged = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(InferenceCall.state == "HIT"),
                func.sum(InferenceCall.charged),
            )
            .select_from(InferenceCall)
            .join(Workflow)
            .where(Workflow.owner_id == owner.id)
        )
    ).one()
    today = datetime.now(UTC).date()
    daily = {(today - timedelta(days=i)).isoformat(): 0 for i in reversed(range(7))}
    day = func.date(Workflow.queued_at)
    for date, count in await db.execute(
        select(day, func.count())
        .where(
            Workflow.owner_id == owner.id,
            Workflow.queued_at
            >= datetime.combine(today - timedelta(days=6), datetime.min.time(), UTC),
        )
        .group_by(day)
    ):
        daily[date.isoformat()] = count
    return Overview(
        backend=services.settings.execution_backend,
        workflows=await counts(Workflow),
        tasks=await counts(WorkflowTask),
        calls=calls,
        hits=hits,
        charged=charged or 0,
        daily_starts=daily,
    )


async def read_page(
    services: Resources, db: AsyncSession, cookie: str | None, workflow_id: UUID, after: int
) -> Events:
    claims = services.auth.verify(cookie)
    user = await resolve_user(db, claims)
    store = Drafts(db, user.id, services.settings.session_secret.get_secret_value())
    return await events(workflow_id, store, after, 100)


@router.websocket("/workflows/{workflow_id}/stream")
async def stream(socket: WebSocket, workflow_id: UUID, after: After = 0) -> None:
    services: Resources = socket.app.state.resources
    origins = socket.headers.getlist("origin")
    if len(origins) != 1 or origins[0] not in services.settings.allowed_origins:
        await socket.close(code=4403)
        return
    cookie = socket.cookies.get(COOKIE)
    accepted = False
    subscriber = None
    try:
        claims = services.auth.verify(cookie)
        services.throttle.check("streams", str(claims.user_id), 20)
        if services.streams.get(claims.user_id, 0) >= 4 or sum(services.streams.values()) >= 64:
            await socket.close(code=4429)
            return
        subscriber = claims.user_id
        services.streams[subscriber] = services.streams.get(subscriber, 0) + 1
        while True:
            # Recheck expiration, session epoch and ownership without holding
            # a connection or the user row lock across a socket write.
            async with services.sessions.begin() as db:
                page = await read_page(services, db, cookie, workflow_id, after)
            if not accepted:
                await socket.accept()
                accepted = True
            if after > page.high_watermark:
                await socket.close(code=4400)
                return
            async with asyncio.timeout(3):
                await socket.send_text(page.model_dump_json())
            if page.items:
                after = page.items[-1].seq
            if page.next_after is not None:
                continue
            try:
                async with asyncio.timeout(0.55):
                    message = await socket.receive()
            except TimeoutError:
                continue
            if message["type"] != "websocket.disconnect":
                await socket.close(code=1008)
            return
    except ServiceError as exc:
        await socket.close(code={401: 4401, 404: 4404, 429: 4429}.get(exc.status, 4403))
    except (TimeoutError, SQLAlchemyError):
        await socket.close(code=1013)
    except (WebSocketDisconnect, OSError):
        return
    finally:
        if subscriber is not None:
            services.streams[subscriber] -= 1
            if not services.streams[subscriber]:
                del services.streams[subscriber]
