"""Private bearer-authenticated control operations and operator-only fleet views."""

from collections import Counter
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from inferencegrid.distributed.backend import DistributedBackend
from inferencegrid.distributed.control import Control, register, rejected
from inferencegrid.distributed.protocol import (
    Claim,
    Completion,
    Decision,
    Fence,
    Heartbeat,
    Registration,
    Renewed,
    Session,
)
from inferencegrid.distributed.relay import loads
from inferencegrid.errors import ServiceError
from inferencegrid.inference.provider import Suggestion
from inferencegrid.orchestration.admission import Spec
from inferencegrid.orchestration.exchange import Ticket
from inferencegrid.orchestration.execution import conflict
from inferencegrid.persistence.models import DispatchOutbox as Outbox
from inferencegrid.persistence.models import ExecutionAttempt as Attempt
from inferencegrid.persistence.models import ExecutionEvent, Worker, Workflow
from pydantic import BaseModel
from redis.exceptions import RedisError
from sqlalchemy import func, select

from .auth import Owner
from .dependencies import Database, Services

internal = APIRouter(prefix="/internal/workers", include_in_schema=False)
router = APIRouter(tags=["operations"])
type Bearer = Annotated[str, Header(alias="Authorization", max_length=512)]


def key(value: str) -> str:
    if not value.startswith("Bearer "):
        raise rejected()
    return value[7:]


@internal.post("", status_code=201)
async def join(
    body: Registration, db: Database, services: Services, authorization: Bearer
) -> Session:
    return await register(db, services.settings, body, key(authorization))


async def authorize(
    worker_id: UUID,
    db: Database,
    services: Services,
    authorization: Bearer,
    instance: Annotated[UUID, Header(alias="X-Worker-Instance")],
) -> Control:
    return await Control.identify(db, services.settings, worker_id, instance, key(authorization))


Controller = Annotated[Control, Depends(authorize, scope="function")]


@internal.post("/{worker_id}/heartbeat")
async def heartbeat(body: Heartbeat, worker: Controller) -> Renewed:
    return await worker.heartbeat(body)


@internal.post("/{worker_id}/claim")
async def claim(body: Claim, worker: Controller) -> Decision:
    return await worker.claim(body)


@internal.post("/{worker_id}/infer")
async def inference(
    worker_id: UUID,
    body: Fence,
    services: Services,
    authorization: Bearer,
    instance: Annotated[UUID, Header(alias="X-Worker-Instance")],
) -> Suggestion:
    # Never depend on a request-scoped worker transaction across generation.
    # Heartbeats and cancellation must remain free to take the workflow lock.
    async with services.sessions.begin() as db:
        worker = await Control.identify(
            db, services.settings, worker_id, instance, key(authorization)
        )
        found = await worker.lookup(body)
        if not found:
            raise conflict()
        row, node, attempt = found
        ticket = Ticket(
            row.id,
            row.owner_id,
            Spec.model_validate(node.spec),
            attempt.id,
            attempt.deadline,
            attempt.generation,
            worker_id,
            True,
        )
    return await services.inference.generate(ticket)


@internal.post("/{worker_id}/finish")
async def finish(body: Completion, worker: Controller, services: Services) -> Decision:
    result = await worker.finish(body)
    # The relay still observes only committed rows. A racing wakeup is
    # harmless because the next scheduler pass scans due work again.
    if isinstance(services.supervisor, DistributedBackend):
        services.supervisor.publish.set()
    return result


class WorkerView(BaseModel):
    id: UUID
    name: str
    instance_id: UUID
    created_at: datetime
    heartbeat_at: datetime
    protocol: str
    capabilities: list[str]
    state: str
    capacity: int
    active: int
    available: int


@router.get("/workers")
async def workers(owner: Owner, db: Database, services: Services) -> list[WorkerView]:
    if owner.role != "operator":
        raise rejected()
    active = await loads(db, services.settings.pool)
    rows = await db.scalars(
        select(Worker)
        .where(Worker.pool == services.settings.pool)
        .order_by(Worker.created_at.desc())
    )
    result = []
    for row in rows:
        used = active.get(row.id, 0)
        remaining = row.capacity - used if row.state in ("AVAILABLE", "BUSY") else 0
        state = (
            ("BUSY" if used >= row.capacity else "AVAILABLE")
            if row.state in ("BUSY", "AVAILABLE")
            else row.state
        )
        result.append(
            WorkerView(
                id=row.id,
                instance_id=row.instance_id,
                name=row.name,
                created_at=row.created_at,
                heartbeat_at=row.heartbeat_at,
                protocol=row.protocol,
                capabilities=row.capabilities,
                state=state,
                capacity=row.capacity,
                active=used,
                available=remaining,
            )
        )
    return result


@router.get("/workers/{worker_id}")
async def worker_status(
    worker_id: UUID, owner: Owner, db: Database, services: Services
) -> WorkerView:
    for row in await workers(owner, db, services):
        if row.id == worker_id:
            return row
    raise ServiceError(404, "NOT_FOUND", "Worker not found.")


@router.get("/metrics/queues")
async def metrics(owner: Owner, db: Database, services: Services) -> dict[str, int | str]:
    fleet = await workers(owner, db, services)
    states = Counter(w.state for w in fleet)
    supervisor = services.supervisor
    if not isinstance(supervisor, DistributedBackend):
        raise ServiceError(404, "NOT_FOUND", "Distributed execution disabled.")
    health: dict[str, int | str]
    try:
        await supervisor.stream.ensure()
        health = {"broker": "ready", **await supervisor.stream.health()}
    except (RedisError, OSError, TimeoutError):
        health = {"broker": "unavailable"}
    pool = services.settings.pool
    waiting, failed, duplicates, reassigned = (
        await db.execute(
            select(
                func.count().filter(Outbox.closed_at.is_(None)),
                func.sum(Outbox.failures),
                func.sum(Outbox.duplicates),
                func.count().filter(Outbox.generation > 1),
            ).where(Outbox.pool == pool)
        )
    ).one()
    expired = await db.scalar(
        select(func.count())
        .select_from(Attempt)
        .join(Worker)
        .where(Worker.pool == pool, Attempt.state == "LOST")
    )
    reclaimed = await db.scalar(
        select(func.count())
        .select_from(ExecutionEvent)
        .join(Workflow)
        .where(
            Workflow.dispatch_pool == pool,
            ExecutionEvent.kind == "lease.acquired",
            ExecutionEvent.data["reclaimed"].as_boolean().is_(True),
        )
    )
    return {
        "reclaimed_deliveries": reclaimed or 0,
        **health,
        "registered": len(fleet),
        "available": states["AVAILABLE"],
        "busy": states["BUSY"],
        "stale": states["STALE"],
        "active_slots": sum(w.active for w in fleet),
        "available_slots": sum(w.available for w in fleet),
        "outbox_backlog": waiting,
        "dispatch_failures": failed or 0,
        "duplicates": duplicates or 0,
        "lease_expirations": expired or 0,
        "reclaimed_tasks": reassigned,
    }
