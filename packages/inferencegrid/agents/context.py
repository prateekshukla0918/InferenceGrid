"""Workflow grant and versioned, task-scoped context for trusted in-process callers."""

import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import AwareDatetime, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from inferencegrid.errors import ServiceError
from inferencegrid.persistence.models import Workflow
from inferencegrid.protocols.agents import (
    OUTPUTS,
    Analysis,
    ContextUpdate,
    Digest,
    Output,
    Report,
    Verification,
)

from .catalog import Contract, Definition, Role
from .registry import Registry


class Bounds(Contract):
    max_depth: int = Field(default=3, ge=0, le=3, strict=True)
    max_tasks: int = Field(default=16, ge=1, le=16, strict=True)
    max_messages: int = Field(default=64, ge=1, le=64, strict=True)
    seconds: int = Field(default=600, ge=1, le=600, strict=True)


DEFAULT_BOUNDS = Bounds()


class Grant(Contract):
    planner: UUID
    members: frozenset[UUID] = Field(min_length=1, max_length=32)
    snapshot_id: Digest
    limits: Bounds
    deadline: AwareDatetime


class Entry(Contract):
    agent_id: UUID
    role: Role
    revision: int
    updated_at: AwareDatetime
    value: Output


READS = {
    Role.PLANNER: set(Role),
    Role.ANALYSIS: {Role.PLANNER},
    Role.VERIFIER: {Role.ANALYSIS},
    Role.SYNTHESIS: {Role.ANALYSIS, Role.VERIFIER},
}


def deny() -> ServiceError:
    return ServiceError(403, "AGENT_DENIED", "Interaction is outside the assigned scope.")


class Workspace:
    def __init__(self, db: AsyncSession, owner: UUID, workflow_id: UUID):
        self.db = db
        self.registry = Registry(db, owner)
        self.id = workflow_id
        self.owner = owner

    async def workflow(self, *, lock: bool = False) -> Workflow:
        query = select(Workflow).where(Workflow.owner_id == self.owner, Workflow.id == self.id)
        # Always refresh after waiting on a concurrent writer. ORM identity maps
        # may still contain the revision read before the competing commit.
        row = (
            await self.db.scalars(
                (query.with_for_update() if lock else query).execution_options(
                    populate_existing=True
                )
            )
        ).one_or_none()
        if row is None:
            raise ServiceError(404, "NOT_FOUND", "Workflow not found.")
        return row

    async def initialize(
        self,
        planner: UUID,
        members: frozenset[UUID],
        snapshot_id: str,
        limits: Bounds = DEFAULT_BOUNDS,
    ) -> Grant:
        row = await self.workflow(lock=True)
        if row.collaboration is not None:
            raise ServiceError(409, "ALREADY_INITIALIZED", "Interaction already initialized.")
        grant = Grant(
            planner=planner,
            members=members,
            snapshot_id=snapshot_id,
            limits=limits,
            deadline=datetime.now(UTC)
            + timedelta(seconds=min(limits.seconds, row.limits["timeout_seconds"])),
        )
        if planner not in members or row.state != "CREATED" or row.provider_mode != "test":
            raise deny()
        for member in sorted(members):
            agent = await self.registry.get(member, active=True)
            if agent.config.scope != "fixture" or (agent.role == Role.PLANNER) != (
                member == planner
            ):
                raise deny()
        row.collaboration = grant.model_dump(mode="json")
        await self.db.flush()
        return grant

    def grant(self, row: Workflow) -> Grant:
        if row.id != self.id or row.owner_id != self.owner or not row.collaboration:
            raise deny()
        return Grant.model_validate(row.collaboration)

    async def participant(self, grant: Grant, agent_id: UUID) -> Definition:
        if agent_id not in grant.members:
            raise deny()
        return await self.registry.get(agent_id, active=True)

    async def read(self, actor: UUID, key: UUID) -> Entry:
        row = await self.workflow()
        grant = self.grant(row)
        agent = await self.participant(grant, actor)
        if grant.deadline <= datetime.now(UTC):
            raise ServiceError(409, "DEADLINE_EXCEEDED", "Interaction expired.")
        raw = row.context.get(str(key))
        if raw is None:
            raise ServiceError(404, "CONTEXT_MISSING", "Context key not found.")
        entry = Entry.model_validate(raw)
        if entry.agent_id != actor and entry.role not in READS[agent.role]:
            raise deny()
        return entry


def apply_context(row: Workflow, agent: Definition, update: ContextUpdate, grant: Grant) -> None:
    """Called only under the bus's workflow lock after task ownership validation."""
    if update.base_revision != row.context_revision:
        raise ServiceError(409, "STALE_CONTEXT", "Refresh context before updating.")
    value = update.patch
    if type(value) is not OUTPUTS[agent.role]:
        raise deny()
    if isinstance(value, (Verification, Report)) and value.snapshot_id != grant.snapshot_id:
        raise deny()
    if isinstance(value, (Analysis, Report)):
        findings = (
            value.findings if isinstance(value, Analysis) else value.verified + value.unresolved
        )
        for finding in findings:
            ref = finding.evidence
            if ref and (ref.workflow_id != row.id or ref.snapshot_id != grant.snapshot_id):
                raise deny()
    key = str(update.namespace)
    if key in row.context:
        raise ServiceError(409, "CONTEXT_EXISTS", "Task outcome already published.")
    entry = Entry(
        agent_id=agent.id,
        role=agent.role,
        revision=row.context_revision + 1,
        updated_at=datetime.now(UTC),
        value=value,
    )
    updated = {**row.context, key: entry.model_dump(mode="json")}
    if len(json.dumps(updated).encode()) > 131072:
        raise ServiceError(413, "CONTEXT_TOO_LARGE", "Workflow context exceeds 128 KiB.")
    row.context = updated
    row.context_revision += 1
