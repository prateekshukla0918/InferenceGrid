from datetime import datetime
from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from inferencegrid.persistence.models import Workflow


class DraftStore:
    """All resource lookups include the authenticated owner, including locked writes."""

    def __init__(self, db: AsyncSession, owner: UUID):
        self.db = db
        self.owned = select(Workflow).where(Workflow.owner_id == owner)

    async def by_id(self, workflow_id: UUID, *, lock: bool = False) -> Workflow | None:
        query = self.owned.where(Workflow.id == workflow_id)
        return (await self.db.scalars(query.with_for_update() if lock else query)).one_or_none()

    async def by_key(self, key: str) -> Workflow | None:
        return (await self.db.scalars(self.owned.where(Workflow.create_key == key))).one_or_none()

    async def page(
        self, limit: int, after: tuple[datetime, UUID] | None, state: str | None
    ) -> list[Workflow]:
        query = self.owned
        if state:
            query = query.where(Workflow.state == state)
        if after:
            query = query.where(tuple_(Workflow.created_at, Workflow.id) < after)
        ordered = query.order_by(Workflow.created_at.desc(), Workflow.id.desc()).limit(limit + 1)
        return list(await self.db.scalars(ordered))
