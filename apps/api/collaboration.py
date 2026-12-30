"""Read projections only. A web session never impersonates an agent."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from inferencegrid.agents.context import Entry, Workspace
from inferencegrid.errors import ServiceError
from inferencegrid.persistence.models import AgentMessage
from pydantic import BaseModel
from sqlalchemy import select

from .auth import Owner
from .dependencies import Database

router = APIRouter(prefix="/workflows/{workflow_id}", tags=["collaboration history"])


class Metadata(BaseModel):
    seq: int
    message_id: UUID
    sender_agent_id: UUID
    recipient_agent_id: UUID
    task_id: UUID
    message_type: str
    protocol_version: str
    correlation_id: UUID
    causation_id: UUID | None
    created_at: datetime
    deadline: datetime


class History(BaseModel):
    items: list[Metadata]
    next_after: int | None


@router.get("/messages")
async def messages(
    workflow_id: UUID,
    owner: Owner,
    db: Database,
    after: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> History:
    await Workspace(db, owner.id, workflow_id).workflow()
    rows = (
        await db.scalars(
            select(AgentMessage)
            .where(
                AgentMessage.owner_id == owner.id,
                AgentMessage.workflow_id == workflow_id,
                AgentMessage.seq > after,
            )
            .order_by(AgentMessage.seq)
            .limit(limit + 1)
        )
    ).all()
    return History(
        items=[Metadata.model_validate(row, from_attributes=True) for row in rows[:limit]],
        next_after=rows[limit - 1].seq if len(rows) > limit else None,
    )


class Snapshot(BaseModel):
    revision: int
    entries: dict[UUID, Entry]


@router.get("/context")
async def snapshot(workflow_id: UUID, owner: Owner, db: Database) -> Snapshot:
    row = await Workspace(db, owner.id, workflow_id).workflow()
    return Snapshot.model_validate({"revision": row.context_revision, "entries": row.context})


@router.get("/context/{task_id}")
async def context_item(workflow_id: UUID, task_id: UUID, owner: Owner, db: Database) -> Entry:
    row = await Workspace(db, owner.id, workflow_id).workflow()
    if str(task_id) not in row.context:
        raise ServiceError(404, "CONTEXT_MISSING", "Context key not found.")
    return Entry.model_validate(row.context[str(task_id)])
