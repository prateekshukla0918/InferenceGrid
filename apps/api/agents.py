import hashlib
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response
from inferencegrid.agents.catalog import (
    AgentInput,
    AgentPatch,
    Capability,
    Definition,
    Match,
    Needs,
    Skill,
)
from inferencegrid.agents.registry import Registry
from inferencegrid.errors import ServiceError
from itsdangerous import BadData, URLSafeSerializer
from pydantic import BaseModel

from .auth import Owner
from .dependencies import Database, Services

router = APIRouter(prefix="/agents", tags=["agent registry"])


def registry(owner: Owner, db: Database) -> Registry:
    return Registry(db, owner.id)


Catalog = Annotated[Registry, Depends(registry, scope="function")]


class Page(BaseModel):
    items: list[Definition]
    next_cursor: str | None


class Capabilities(BaseModel):
    agent_id: UUID
    version: int
    capabilities: tuple[Capability, ...]


def reply(response: Response, agent: Definition) -> Definition:
    response.headers["ETag"] = f'"{agent.version}"'
    return agent


@router.post("", status_code=201)
async def register(catalog: Catalog, body: AgentInput, response: Response) -> Definition:
    return reply(response, await catalog.register(body))


@router.get("")
async def listing(
    catalog: Catalog,
    services: Services,
    capability: Skill | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=1024)] = None,
) -> Page:
    signer = URLSafeSerializer(
        services.settings.session_secret.get_secret_value(),
        salt="inferencegrid.agents.v1",
        signer_kwargs={"digest_method": hashlib.sha256},
    )
    after = None
    if cursor is not None:
        try:
            owner, skill, created, identifier = signer.loads(cursor)
            if owner != str(catalog.owner) or skill != capability:
                raise ValueError
            after = datetime.fromisoformat(created), UUID(identifier)
        except (BadData, ValueError, TypeError):
            raise ServiceError(400, "INVALID_CURSOR", "Invalid agent cursor.") from None
    rows, following = await catalog.page(limit, after, capability)
    token = (
        signer.dumps([str(catalog.owner), capability, following[0].isoformat(), str(following[1])])
        if following
        else None
    )
    return Page(items=rows, next_cursor=token)


@router.post("/discover")
async def discover(catalog: Catalog, body: Needs) -> Match:
    match = await catalog.select(body)
    if match is None:
        raise ServiceError(404, "NO_ELIGIBLE_AGENT", "No available agent meets the requirements.")
    return match


@router.get("/{agent_id}")
async def get(catalog: Catalog, agent_id: UUID, response: Response) -> Definition:
    return reply(response, await catalog.get(agent_id))


@router.get("/{agent_id}/capabilities")
async def capabilities(catalog: Catalog, agent_id: UUID) -> Capabilities:
    agent = await catalog.get(agent_id)
    return Capabilities(agent_id=agent_id, version=agent.version, capabilities=agent.capabilities)


@router.patch("/{agent_id}", status_code=201)
async def update(
    catalog: Catalog,
    agent_id: UUID,
    body: AgentPatch,
    response: Response,
    match: Annotated[str, Header(alias="If-Match", max_length=48)],
) -> Definition:
    return reply(response, await catalog.update(agent_id, match, body))
