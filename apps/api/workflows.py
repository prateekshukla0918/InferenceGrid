from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response
from inferencegrid.orchestration.contracts import Draft, DraftPatch, Mode
from inferencegrid.orchestration.drafts import Drafts
from inferencegrid.orchestration.lifecycle import WorkflowState
from inferencegrid.persistence.models import Workflow
from pydantic import BaseModel

from .auth import Owner
from .dependencies import Database, Services

router = APIRouter(prefix="/workflows", tags=["workflow drafts"])


def drafts(db: Database, owner: Owner, services: Services) -> Drafts:
    return Drafts(db, owner.id, services.settings.session_secret.get_secret_value())


Store = Annotated[Drafts, Depends(drafts, scope="function")]
Match = Annotated[str, Header(alias="If-Match", max_length=48)]


class Summary(BaseModel):
    id: UUID
    name: str
    state: WorkflowState
    provider_mode: Mode
    revision: int
    created_at: datetime


class Detail(Draft):
    id: UUID
    state: WorkflowState
    revision: int
    created_at: datetime
    event_seq: int
    counts_by_state: dict[str, int]
    queued_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    cancel_requested_at: datetime | None
    deadline: datetime | None
    error_code: str | None
    generated_count: int
    tokens_used: int = 0
    tokens_reserved: int = 0


class Page(BaseModel):
    items: list[Summary]
    next_cursor: str | None


def detail(row: Workflow, response: Response) -> Detail:
    response.headers["ETag"] = f'"{row.revision}"'
    return Detail.model_validate(
        {
            "id": row.id,
            "state": row.state,
            "revision": row.revision,
            "created_at": row.created_at,
            "event_seq": row.event_seq,
            "counts_by_state": row.counts,
            "queued_at": row.queued_at,
            "started_at": row.started_at,
            "finished_at": row.finished_at,
            "cancel_requested_at": row.cancel_requested_at,
            "deadline": row.deadline,
            "error_code": row.error_code,
            "generated_count": row.generated_count,
            "tokens_used": row.tokens_used,
            "tokens_reserved": row.tokens_reserved,
            "name": row.name,
            "graph": row.definition,
            "limits": row.limits,
            "failure_policy": row.failure_policy,
            "provider_mode": row.provider_mode,
        }
    )


@router.post("", status_code=201, responses={200: {"model": Detail}})
async def create(
    body: Draft,
    services: Services,
    response: Response,
    store: Store,
    key: Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[\x20-\x7E]{1,128}$")],
) -> Detail:
    services.throttle.check("draft", str(store.owner), 12)
    row, created = await store.create(body, key)
    response.status_code = 201 if created else 200
    response.headers["Location"] = f"/api/v1/workflows/{row.id}"
    return detail(row, response)


@router.get("")
async def history(
    store: Store,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=1024)] = None,
    state: WorkflowState | None = None,
) -> Page:
    rows, following = await store.page(limit, cursor, state)
    return Page(
        items=[Summary.model_validate(row, from_attributes=True) for row in rows],
        next_cursor=following,
    )


@router.get("/{workflow_id}")
async def retrieve(workflow_id: UUID, store: Store, response: Response) -> Detail:
    return detail(await store.get(workflow_id), response)


@router.patch("/{workflow_id}")
async def update(
    workflow_id: UUID, body: DraftPatch, match: Match, store: Store, response: Response
) -> Detail:
    return detail(await store.update(workflow_id, match, body), response)


@router.delete("/{workflow_id}", status_code=204)
async def delete(workflow_id: UUID, match: Match, store: Store) -> None:
    await store.delete(workflow_id, match)
