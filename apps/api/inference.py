"""Owner-scoped ledgers and operator-only catalog and aggregate views."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter
from inferencegrid.errors import ServiceError
from inferencegrid.inference.catalog import Model
from inferencegrid.persistence.models import ExecutionAttempt
from inferencegrid.persistence.models import InferenceCall as Call
from pydantic import BaseModel
from sqlalchemy import func, select

from .auth import Owner
from .dependencies import Database, Services
from .workflows import Store

router = APIRouter(tags=["inference"])


class Availability(BaseModel):
    model: Model
    health: str


@router.get("/models")
async def models(owner: Owner, services: Services) -> list[Availability]:
    if owner.role != "operator":
        raise ServiceError(403, "FORBIDDEN", "Operator role required.")
    registered = services.settings.models
    statuses = await services.inference.statuses(registered)
    return [Availability(model=m, health=statuses[m.name]) for m in registered]


class Usage(BaseModel):
    id: UUID
    created_at: datetime
    task_id: UUID
    generation: int
    attempt_id: UUID
    try_no: int
    mode: str
    capability: str
    model: str | None
    version: str | None
    policy: str
    routing: dict[str, str]
    state: str
    cache_status: str
    reserved: int
    charged: int
    usage: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int
    error_code: str | None


@router.get("/workflows/{workflow_id}/inference")
async def history(workflow_id: UUID, store: Store) -> list[Usage]:
    await store.get(workflow_id)
    rows = await store.db.execute(
        select(Call, ExecutionAttempt)
        .join(ExecutionAttempt)
        .where(Call.workflow_id == workflow_id)
        .order_by(Call.created_at, Call.id)
    )
    return [
        Usage.model_validate(
            {**vars(call), "task_id": attempt.task_id, "generation": attempt.generation}
        )
        for call, attempt in rows
    ]


class Metrics(BaseModel):
    mode: str
    model: str | None
    version: str | None
    requests: int
    failures: int
    hits: int
    active: int
    charged: int
    mean_latency_ms: float | None


@router.get("/metrics/inference")
async def metrics(owner: Owner, db: Database) -> list[Metrics]:
    if owner.role != "operator":
        raise ServiceError(403, "FORBIDDEN", "Operator role required.")
    result = await db.execute(
        select(
            Call.mode,
            Call.model,
            Call.version,
            func.count().label("requests"),
            func.count().filter(Call.error_code.is_not(None)).label("failures"),
            func.count().filter(Call.state == "HIT").label("hits"),
            func.count().filter(Call.state == "RESERVED").label("active"),
            func.sum(Call.charged).label("charged"),
            func.avg(Call.latency_ms).filter(Call.state == "SUCCEEDED").label("mean_latency_ms"),
        )
        .group_by(Call.mode, Call.model, Call.version)
        .order_by(Call.mode, Call.model, Call.version)
    )
    return [Metrics.model_validate(row) for row in result.mappings()]
