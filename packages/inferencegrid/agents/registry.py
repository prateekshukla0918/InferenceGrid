from datetime import datetime
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from inferencegrid.errors import ServiceError
from inferencegrid.persistence.models import AgentCapability, AgentDefinition

from .catalog import (
    SCHEMAS,
    AgentInput,
    AgentPatch,
    Capability,
    Definition,
    Match,
    Needs,
    Role,
    Skill,
    order,
    rank,
)


def view(row: AgentDefinition) -> Definition:
    input_name, output_name = SCHEMAS[Role(row.role)]
    return Definition.model_validate(
        {
            "id": row.id,
            "version": row.version,
            "name": row.name,
            "description": row.description,
            "role": row.role,
            "builtin": row.builtin,
            "current": row.current,
            "config": row.config,
            "tool_grants": row.tool_grants,
            "enabled": row.enabled,
            "capabilities": [
                Capability.model_validate(c, from_attributes=True) for c in row.capabilities
            ],
            "input_schema": input_name,
            "output_schema": output_name,
        }
    )


class Registry:
    def __init__(self, db: AsyncSession, owner: UUID):
        self.db = db
        self.owner = owner
        self.owned = (
            select(AgentDefinition)
            .where(AgentDefinition.owner_id == owner)
            .options(selectinload(AgentDefinition.capabilities))
            .execution_options(populate_existing=True)
        )

    async def register(self, body: AgentInput) -> Definition:
        if body.name.lower().startswith("system."):
            raise ServiceError(403, "RESERVED_NAME", "System names are reserved.")
        return await self._insert(body, 1, builtin=False)

    async def _insert(self, body: AgentInput, version: int, *, builtin: bool) -> Definition:
        row = AgentDefinition(
            owner_id=self.owner,
            version=version,
            name=body.name,
            description=body.description,
            role=body.role.value,
            config=body.config.model_dump(mode="json"),
            tool_grants=list(body.tool_grants),
            enabled=body.enabled,
            builtin=builtin,
            current=True,
            capabilities=[
                AgentCapability(
                    capability=c.capability.value,
                    version=c.version,
                    constraints=c.constraints.model_dump(mode="json"),
                )
                for c in body.capabilities
            ],
        )
        self.db.add(row)
        await self.db.flush()
        return view(row)

    async def get(self, identifier: UUID, *, active: bool = False) -> Definition:
        query = self.owned.where(AgentDefinition.id == identifier)
        if active:
            # Prevent revocation between permission check and message commit.
            query = query.with_for_update(read=True)
        row = (await self.db.scalars(query)).one_or_none()
        if row is None:
            raise ServiceError(404, "AGENT_NOT_FOUND", "Agent not found.")
        result = view(row)
        if active and not result.available:
            raise ServiceError(409, "AGENT_UNAVAILABLE", "Agent revision unavailable.")
        return result

    async def update(self, identifier: UUID, etag: str, patch: AgentPatch) -> Definition:
        row = (
            await self.db.scalars(
                self.owned.where(AgentDefinition.id == identifier).with_for_update()
            )
        ).one_or_none()
        if row is None:
            raise ServiceError(404, "AGENT_NOT_FOUND", "Agent not found.")
        if row.builtin:
            raise ServiceError(403, "BUILTIN_READ_ONLY", "System definitions are read-only.")
        if not row.current or etag != f'"{row.version}"':
            raise ServiceError(412, "STALE_REVISION", "Refresh the agent definition.")
        values = view(row).model_dump(include=set(AgentInput.model_fields))
        values.update(patch.model_dump(exclude_none=True))
        try:
            updated = AgentInput.model_validate(values)
        except ValidationError:
            raise ServiceError(
                422, "AGENT_POLICY", "Invalid capability or configuration change."
            ) from None
        # Retire and replace under the same lock. Old references remain auditable.
        row.current = False
        await self.db.flush()
        return await self._insert(updated, row.version + 1, builtin=False)

    async def page(
        self, limit: int, after: tuple[datetime, UUID] | None, skill: Skill | None
    ) -> tuple[list[Definition], tuple[datetime, UUID] | None]:
        query = self.owned.where(AgentDefinition.current)
        if skill:
            query = query.where(
                AgentDefinition.enabled,
                AgentDefinition.config["available"].as_boolean(),
                AgentDefinition.capabilities.any(AgentCapability.capability == skill.value),
            )
        if after:
            query = query.where(tuple_(AgentDefinition.created_at, AgentDefinition.id) < after)
        rows = (
            await self.db.scalars(
                query.order_by(AgentDefinition.created_at.desc(), AgentDefinition.id.desc()).limit(
                    limit + 1
                )
            )
        ).all()
        following = (rows[limit - 1].created_at, rows[limit - 1].id) if len(rows) > limit else None
        return [view(row) for row in rows[:limit]], following

    async def select(self, needs: Needs, *, members: frozenset[UUID] | None = None) -> Match | None:
        query = self.owned.where(AgentDefinition.current, AgentDefinition.enabled)
        if members is not None:
            query = query.where(AgentDefinition.id.in_(members))
        for required in needs.required:
            query = query.where(
                AgentDefinition.capabilities.any(AgentCapability.capability == required.value)
            )
        # Stream bounded batches instead of sorting an owner's entire registry in memory.
        rows = await self.db.stream_scalars(query.execution_options(yield_per=64))
        best = None
        async for row in rows:
            candidate = rank(view(row), needs)
            if candidate and (best is None or order(candidate) < order(best)):
                best = candidate
        return best
