from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import AsyncClient
from inferencegrid.agents.catalog import PRIMARY, Needs, Role, Skill, allowed_tools
from inferencegrid.agents.context import DEFAULT_BOUNDS, Bounds, Grant, Workspace
from inferencegrid.protocols.agents import ContextUpdate, Envelope, Plan
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .support import sign_in
from .test_drafts import create


@dataclass
class Setup:
    sessions: async_sessionmaker[AsyncSession]
    owner: UUID
    workflow: UUID
    agents: dict[Role, UUID]
    grant: Grant

    def workspace(self, db: AsyncSession) -> Workspace:
        return Workspace(db, self.owner, self.workflow)

    def root(self) -> Envelope:
        return Envelope(
            workflow_id=self.workflow,
            task_id=uuid4(),
            sender_agent_id=self.grant.planner,
            recipient_agent_id=self.grant.planner,
            message_type="capability.discover",
            correlation_id=uuid4(),
            causation_id=None,
            created_at=datetime.now(UTC),
            deadline=self.grant.deadline,
            payload=Needs(required=(Skill.PLAN,)),
        )


def context_update(root: Envelope) -> Envelope:
    return root.model_copy(
        update={
            "message_id": uuid4(),
            "created_at": datetime.now(UTC),
            "causation_id": root.message_id,
            "message_type": "context.update",
            "payload": ContextUpdate(
                base_revision=0,
                namespace=root.task_id,
                patch=Plan(steps=(Skill.ANALYZE, Skill.VERIFY, Skill.REPORT)),
            ),
        }
    )


async def setup(
    app: FastAPI,
    client: AsyncClient,
    *,
    roles: tuple[Role, ...] = tuple(Role),
    bounds: Bounds = DEFAULT_BOUNDS,
    snapshot: str = "a" * 64,
    second_analyst: bool = False,
) -> Setup:
    await sign_in(client)
    owner = UUID((await client.get("auth/me")).json()["user"]["id"])
    agents = {}
    for role in roles:
        data = {
            "name": role.value,
            "role": role.value,
            "capabilities": [{"capability": PRIMARY[role].value}],
            "tool_grants": list(allowed_tools(role)),
        }
        agents[role] = UUID(
            (await client.post("agents", json=data)).raise_for_status().json()["id"]
        )
    members = set(agents.values())
    if second_analyst:
        second = await client.post(
            "agents",
            json={
                "name": "second",
                "role": "analysis",
                "capabilities": [{"capability": Skill.ANALYZE.value}],
                "tool_grants": ["fixture.read"],
            },
        )
        members.add(UUID(second.raise_for_status().json()["id"]))
    workflow = UUID((await create(client)).json()["id"])
    sessions = app.state.resources.sessions
    async with sessions.begin() as db:
        grant = await Workspace(db, owner, workflow).initialize(
            agents[Role.PLANNER], frozenset(members), snapshot, bounds
        )
    return Setup(sessions, owner, workflow, agents, grant)
