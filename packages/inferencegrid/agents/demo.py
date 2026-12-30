"""Run the fixed four-agent fixture review and inspect committed state from a fresh session."""

import asyncio
import json
import secrets
import sys
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from inferencegrid.authentication import Authentication
from inferencegrid.config import Settings, load_settings
from inferencegrid.errors import ServiceError
from inferencegrid.observability.logging import configure, correlation_id
from inferencegrid.orchestration.contracts import Draft, Graph, Node
from inferencegrid.orchestration.drafts import Drafts
from inferencegrid.persistence.database import make_engine
from inferencegrid.persistence.models import AgentMessage
from inferencegrid.protocols.agents import (
    AnalysisInput,
    Plan,
    PlanInput,
    Report,
    SynthesisInput,
    Task,
    VerificationInput,
)

from .builtins import provision
from .catalog import Contract, Needs, Role, Skill
from .context import Entry, Workspace
from .delegation import Delegator, Exchange
from .evidence import read_fixture, snapshot
from .registry import Registry


class DemoSummary(Contract):
    workflow_id: UUID
    state: str
    report: Report
    versions: dict[Role, int]
    messages: list[str]


def require_success(exchange: Exchange) -> None:
    if exchange.result.status != "succeeded":
        raise ServiceError(409, exchange.result.errors[0].code, "Fixture interaction failed.")


async def collaborate(space: Workspace, correlation: UUID) -> Report:
    """This is a fixed local demonstration, never a workflow start or graph traversal."""
    grant = space.grant(await space.workflow())
    engine = Delegator(space)
    question = "The service runs in two regions."
    root = await engine.plan(
        PlanInput(snapshot_id=grant.snapshot_id, question=question), correlation
    )
    require_success(root)
    if Plan.model_validate(root.result.output).steps != (Skill.ANALYZE, Skill.VERIFY, Skill.REPORT):
        raise ServiceError(422, "UNSUPPORTED_PLAN", "Unknown fixture plan.")
    analysis = await engine.delegate(
        grant.planner,
        root.message,
        Task(
            requirements=Needs(
                required=(Skill.ANALYZE,), optional=(Skill.INVENTORY,), tools=("fixture.read",)
            ),
            input=AnalysisInput(snapshot_id=grant.snapshot_id, claim=question),
        ),
    )
    require_success(analysis)
    review = await engine.delegate(
        grant.planner,
        root.message,
        Task(
            requirements=Needs(required=(Skill.VERIFY,), tools=("fixture.read",)),
            input=VerificationInput(
                snapshot_id=grant.snapshot_id, analysis_id=analysis.result.task_id
            ),
        ),
    )
    require_success(review)
    synthesis = await engine.delegate(
        grant.planner,
        root.message,
        Task(
            requirements=Needs(required=(Skill.REPORT,)),
            input=SynthesisInput(
                snapshot_id=grant.snapshot_id,
                analysis_id=analysis.result.task_id,
                verification_id=review.result.task_id,
            ),
        ),
    )
    require_success(synthesis)
    return Report.model_validate(synthesis.result.output)


async def inspect(space: Workspace) -> DemoSummary:
    row = await space.workflow()
    entries = [Entry.model_validate(value) for value in row.context.values()]
    report = next(value.value for value in entries if isinstance(value.value, Report))
    messages = await space.db.scalars(
        select(AgentMessage.message_type)
        .where(AgentMessage.owner_id == space.owner, AgentMessage.workflow_id == space.id)
        .order_by(AgentMessage.seq)
    )
    return DemoSummary(
        workflow_id=row.id,
        state=row.state,
        report=report,
        versions={entry.role: entry.revision for entry in entries},
        messages=list(messages),
    )


async def demonstrate(
    settings: Settings, sessions: async_sessionmaker[AsyncSession]
) -> DemoSummary:
    if settings.env == "production":
        raise ServiceError(403, "LOCAL_ONLY", "Use a development or test database.")
    source = snapshot(await asyncio.to_thread(read_fixture))
    trace = uuid4()
    token = correlation_id.set(trace)
    try:
        async with sessions.begin() as db:
            owner = (
                await Authentication(settings).register(
                    db, f"demo-{uuid4().hex}@example.org", secrets.token_urlsafe(32)
                )
            ).id
            agents = await provision(Registry(db, owner))
            planner = agents[Role.PLANNER].id
            draft = Draft(
                name="Fixture review",
                provider_mode="test",
                graph=Graph(
                    nodes=[
                        Node(
                            key="review",
                            agent_id=planner,
                            capability="workflow.plan",
                            priority=1,
                            input={"snapshot_id": source},
                        )
                    ],
                    edges=[],
                ),
            )
            row, _ = await Drafts(db, owner, settings.session_secret.get_secret_value()).create(
                draft, uuid4().hex
            )
            workflow_id = row.id
            space = Workspace(db, owner, workflow_id)
            await space.initialize(planner, frozenset(a.id for a in agents.values()), source)
            await collaborate(space, trace)
        async with sessions() as fresh:
            return await inspect(Workspace(fresh, owner, workflow_id))
    finally:
        correlation_id.reset(token)


async def main() -> None:
    settings = load_settings()
    configure(settings.log_level, stream=sys.stderr)
    engine = make_engine(settings)
    try:
        summary = await demonstrate(settings, async_sessionmaker(engine, expire_on_commit=False))
        print(json.dumps(summary.model_dump(mode="json"), indent=2))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
