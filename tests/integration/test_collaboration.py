import asyncio
import sys
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from inferencegrid.agents.builtins import Access, Verifier
from inferencegrid.agents.bus import LocalBus
from inferencegrid.agents.catalog import AgentPatch, Needs, Role, Skill
from inferencegrid.agents.context import Bounds, Workspace
from inferencegrid.agents.delegation import Delegator
from inferencegrid.agents.demo import DemoSummary, demonstrate
from inferencegrid.agents.evidence import read_fixture, snapshot
from inferencegrid.config import Settings
from inferencegrid.errors import ServiceError
from inferencegrid.persistence.models import AgentMessage, ExecutionEvent, Workflow
from inferencegrid.protocols.agents import (
    Acceptance,
    Analysis,
    AnalysisInput,
    Cancellation,
    ContextUpdate,
    Delegation,
    Envelope,
    Finding,
    Plan,
    PlanInput,
    Task,
    Verification,
    VerificationInput,
    canonical,
    decode,
)
from sqlalchemy import select

from .interactions import Setup, setup


def assignment(seed: Setup, claim: str = "Claim") -> Task:
    return Task(
        input=AnalysisInput(snapshot_id=seed.grant.snapshot_id, claim=claim),
        requirements=Needs(required=(Skill.ANALYZE,), tools=("fixture.read",)),
    )


def request(seed: Setup) -> PlanInput:
    return PlanInput(snapshot_id=seed.grant.snapshot_id, question="Fixture review")


async def test_persisted_demo_and_restarted_reader(app: FastAPI, settings: Settings) -> None:
    sessions = app.state.resources.sessions
    summary = await demonstrate(settings, sessions)
    assert summary.state == "CREATED"
    assert summary.report.mode == "deterministic-rules"
    assert summary.versions == {
        Role.PLANNER: 1,
        Role.ANALYSIS: 2,
        Role.VERIFIER: 3,
        Role.SYNTHESIS: 4,
    }
    assert len(summary.messages) == 17 and summary.messages.count("task.delegate") == 3
    assert [
        (f.evidence.path, f.evidence.start_line, f.claim)
        for f in summary.report.verified
        if f.evidence
    ] == [
        ("service.ini", 2, "Declared component is ledger-reader."),
        ("dependencies.txt", 1, "Declared PostgreSQL version is 17."),
    ]
    assert [f.claim for f in summary.report.unresolved] == ["The service runs in two regions."]
    async with sessions.begin() as db:
        row = await db.get(Workflow, summary.workflow_id)
        assert row is not None
        owner = row.owner_id
        space = Workspace(db, owner, row.id)
        grant = space.grant(row)
        with pytest.raises(ServiceError, match="BUILTIN_READ_ONLY"):
            await space.registry.update(grant.planner, '"1"', AgentPatch(enabled=False))
        messages = (
            await db.scalars(
                select(AgentMessage)
                .where(AgentMessage.workflow_id == row.id)
                .order_by(AgentMessage.seq)
            )
        ).all()
        events = (
            await db.scalars(
                select(ExecutionEvent)
                .where(ExecutionEvent.workflow_id == row.id, ExecutionEvent.seq > 1)
                .order_by(ExecutionEvent.seq)
            )
        ).all()
        assert len(events) == len(messages) == 17
        seen: set[UUID] = set()
        for message, event in zip(messages, events, strict=True):
            envelope = Envelope.model_validate(message, from_attributes=True)
            assert decode(canonical(envelope)) == envelope
            assert event.seq == message.seq and event.data["message_id"] == str(message.message_id)
            assert event.kind == "agent." + message.message_type.removeprefix("agent.")
            assert event.correlation_id == message.correlation_id == messages[0].correlation_id
            assert "ledger-reader" not in str(event.data) and "two regions" not in str(event.data)
            assert message.causation_id in seen if seen else message.causation_id is None
            seen.add(message.message_id)
        assert row.context_revision == 4 and row.event_seq == 18
        review = next(m for m in messages if m.message_type == "verification.result")
        assert [d["status"] for d in review.payload["decisions"]] == [
            "verified",
            "verified",
            "insufficient",
        ]
    # A new interpreter cannot reuse the service's ORM identity map or in-memory state.
    reader = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        """
import asyncio, sys
from uuid import UUID
from sqlalchemy.ext.asyncio import async_sessionmaker
from inferencegrid.agents.context import Workspace
from inferencegrid.agents.demo import inspect
from inferencegrid.config import load_settings
from inferencegrid.persistence.database import make_engine
async def read():
    settings=load_settings()
    assert settings.env=="test"
    engine=make_engine(settings)
    async with async_sessionmaker(engine)() as db:
        result=await inspect(Workspace(db,UUID(sys.argv[1]),UUID(sys.argv[2])))
        print(result.model_dump_json())
    await engine.dispose()
asyncio.run(read())
""",
        str(owner),
        str(summary.workflow_id),
        stdout=asyncio.subprocess.PIPE,
    )
    data, _ = await asyncio.wait_for(reader.communicate(), timeout=30)
    assert reader.returncode == 0 and DemoSummary.model_validate_json(data) == summary


async def test_assignment_authority_scope_and_repetition(app: FastAPI, client: AsyncClient) -> None:
    seed = await setup(app, client, snapshot=snapshot(read_fixture()))
    actor = seed.grant.planner
    async with seed.sessions.begin() as db:
        space = seed.workspace(db)
        engine = Delegator(space)
        task = assignment(seed)
        with pytest.raises(ServiceError, match="AGENT_DENIED"):
            await engine.plan(PlanInput(snapshot_id=seed.grant.snapshot_id, question=" "), uuid4())
        root = await engine.plan(
            PlanInput(snapshot_id=seed.grant.snapshot_id, question="Test", goal="analysis"), uuid4()
        )
        assert root.result.output == Plan(steps=(Skill.ANALYZE,))
        with pytest.raises(ServiceError, match="AGENT_DENIED"):
            await engine.delegate(seed.agents[Role.ANALYSIS], root.message, task)
        with pytest.raises(ServiceError, match="AGENT_DENIED"):
            await engine.delegate(
                actor,
                root.message,
                Task(input=task.input, requirements=Needs(required=(Skill.ANALYZE,))),
            )
        expired = root.message.model_copy(
            update={"deadline": datetime.now(UTC) - timedelta(seconds=1)}
        )
        with pytest.raises(ServiceError, match="DEADLINE_EXCEEDED"):
            await engine.delegate(actor, expired, task)
        result = await engine.delegate(actor, root.message, task)
        assert result.result.status == "succeeded" and len(result.result.evidence) == 2
        with pytest.raises(ServiceError, match="REPEATED_DELEGATION"):
            await engine.delegate(actor, root.message, task)
        with pytest.raises(ServiceError, match="AGENT_DENIED"):
            await engine.delegate(actor, result.message, task)
        with pytest.raises(ServiceError, match="AGENT_DENIED"):
            await engine.delegate(
                actor,
                root.message,
                Task(
                    input=VerificationInput(
                        snapshot_id=seed.grant.snapshot_id, analysis_id=result.result.task_id
                    ),
                    requirements=Needs(required=(Skill.VERIFY,), tools=("fixture.read",)),
                ),
            )
        assert (await space.workflow()).context_revision == 2


@pytest.mark.parametrize(
    ("roles", "bounds", "error"),
    [
        ((Role.PLANNER,), Bounds(), "NO_ELIGIBLE_AGENT"),
        (tuple(Role), Bounds(max_depth=0), "DEPTH_LIMIT"),
        (tuple(Role), Bounds(max_tasks=1), "TASK_LIMIT"),
        (tuple(Role), Bounds(max_messages=6), "MESSAGE_LIMIT"),
    ],
)
async def test_limits_and_no_partial_patch(
    app: FastAPI, client: AsyncClient, roles: tuple[Role, ...], bounds: Bounds, error: str
) -> None:
    seed = await setup(app, client, snapshot=snapshot(read_fixture()), roles=roles, bounds=bounds)
    async with seed.sessions.begin() as db:
        engine = Delegator(seed.workspace(db))
        root = await engine.plan(request(seed), uuid4())
        if error == "TASK_LIMIT":
            await engine.delegate(seed.grant.planner, root.message, assignment(seed))
        with pytest.raises(ServiceError, match=error):
            await engine.delegate(
                seed.grant.planner, root.message, assignment(seed, "Another claim")
            )
    async with seed.sessions() as db:
        assert (await seed.workspace(db).workflow()).context_revision == (
            2 if error == "TASK_LIMIT" else 1
        )


async def test_changed_source_is_a_persistent_failure(app: FastAPI, client: AsyncClient) -> None:
    seed = await setup(app, client)
    async with seed.sessions.begin() as db:
        engine = Delegator(seed.workspace(db))
        root = await engine.plan(request(seed), uuid4())
        failed = await engine.delegate(seed.grant.planner, root.message, assignment(seed))
        assert failed.result.status == "failed" and failed.result.output is None
        assert failed.result.errors[0].code == "SOURCE_CHANGED"
    async with seed.sessions() as db:
        assert (await seed.workspace(db).workflow()).context_revision == 1
        saved = await db.get(AgentMessage, failed.message.message_id)
        assert saved and saved.message_type == "agent.failure"
        assert saved.payload == {"code": "SOURCE_CHANGED", "detail": "Interaction failed."}


async def accepted(
    seed: Setup, bus: LocalBus, root: Envelope, agent: UUID, claim: str, revision: int
) -> Envelope:
    delivery = root.model_copy(
        update={
            "message_id": uuid4(),
            "task_id": uuid4(),
            "created_at": datetime.now(UTC),
            "recipient_agent_id": agent,
            "message_type": "task.delegate",
            "causation_id": root.message_id,
            "payload": Delegation(capability=Skill.ANALYZE, depth=1, task=assignment(seed, claim)),
        }
    )
    await bus.submit(seed.grant.planner, delivery)
    ack = delivery.model_copy(
        update={
            "message_id": uuid4(),
            "created_at": datetime.now(UTC),
            "causation_id": delivery.message_id,
            "sender_agent_id": agent,
            "recipient_agent_id": seed.grant.planner,
            "message_type": "task.accept",
            "payload": Acceptance(context_revision=revision),
        }
    )
    return (await bus.submit(agent, ack)).message


def update(ack: Envelope, revision: int, analysis: Analysis) -> Envelope:
    return ack.model_copy(
        update={
            "message_id": uuid4(),
            "created_at": datetime.now(UTC),
            "causation_id": ack.message_id,
            "message_type": "context.update",
            "payload": ContextUpdate(base_revision=revision, namespace=ack.task_id, patch=analysis),
        }
    )


async def test_two_agents_race_and_rebase_disjoint_results(
    app: FastAPI, client: AsyncClient
) -> None:
    seed = await setup(app, client, second_analyst=True)
    planner = seed.grant.planner
    first = seed.agents[Role.ANALYSIS]
    (second,) = seed.grant.members - set(seed.agents.values())
    output = Analysis(findings=(Finding(category="unverified", claim="Unsupported"),))
    async with seed.sessions.begin() as db:
        space = seed.workspace(db)
        root = await Delegator(space).plan(request(seed), uuid4())
        bus = LocalBus(space)
        a = await accepted(seed, bus, root.message, first, "Claim A", 1)
        b = await accepted(seed, bus, root.message, second, "Claim B", 1)
        with pytest.raises(ServiceError, match="AGENT_DENIED"):
            await bus.submit(
                first, update(b, 1, output).model_copy(update={"sender_agent_id": first})
            )
        with pytest.raises(ServiceError, match="AGENT_DENIED"):
            await bus.submit(
                first,
                update(a, 1, output).model_copy(
                    update={
                        "payload": ContextUpdate(base_revision=1, namespace=b.task_id, patch=output)
                    }
                ),
            )
        with pytest.raises(ServiceError, match="AGENT_DENIED"):
            await bus.submit(
                first,
                update(a, 1, output).model_copy(
                    update={
                        "payload": ContextUpdate(
                            base_revision=1, namespace=a.task_id, patch=Plan(steps=(Skill.ANALYZE,))
                        )
                    }
                ),
            )
    barrier = asyncio.Barrier(2)

    async def write(ack: Envelope) -> str:
        async with seed.sessions.begin() as db:
            space = seed.workspace(db)
            assert (await space.workflow()).context_revision == 1
            await barrier.wait()
            try:
                await LocalBus(space).submit(ack.sender_agent_id, update(ack, 1, output))
                return "ok"
            except ServiceError as exc:
                return exc.code

    outcomes = await asyncio.gather(write(a), write(b))
    assert sorted(outcomes) == ["STALE_CONTEXT", "ok"]
    loser = (a, b)[outcomes.index("STALE_CONTEXT")]
    async with seed.sessions.begin() as db:
        space = seed.workspace(db)
        assert (await space.workflow()).context_revision == 2
        await LocalBus(space).submit(loser.sender_agent_id, update(loser, 2, output))
        assert (await space.workflow()).context_revision == 3
        for ack in (a, b):
            assert (await space.read(planner, ack.task_id)).agent_id == ack.sender_agent_id
        with pytest.raises(ServiceError, match="AGENT_DENIED"):
            await space.read(first, b.task_id)


async def test_oversize_context_and_cancellation_are_atomic(
    app: FastAPI, client: AsyncClient
) -> None:
    seed = await setup(app, client)
    actor = seed.agents[Role.ANALYSIS]
    planner = seed.grant.planner
    output = Analysis(
        findings=tuple(Finding(category="unverified", claim="🌐" * 256) for _ in range(12))
    )
    async with seed.sessions.begin() as db:
        space = seed.workspace(db)
        root = await Delegator(space).plan(request(seed), uuid4())
        bus = LocalBus(space)
        for rev in range(1, 4):
            ack = await accepted(seed, bus, root.message, actor, f"Claim {rev}", rev)
            await bus.submit(actor, update(ack, rev, output))
        last = await accepted(seed, bus, root.message, actor, "Final claim", 4)
        oversized = update(last, 4, output)
        with pytest.raises(ServiceError, match="CONTEXT_TOO_LARGE"):
            await bus.submit(actor, oversized)
        assert await db.get(AgentMessage, oversized.message_id) is None
        assert (await space.workflow()).context_revision == 4
        cancelled = last.model_copy(
            update={
                "message_id": uuid4(),
                "message_type": "cancellation",
                "sender_agent_id": planner,
                "recipient_agent_id": actor,
                "causation_id": last.message_id,
                "created_at": datetime.now(UTC),
                "payload": Cancellation(scope="workflow", reason="budget"),
            }
        )
        await bus.submit(planner, cancelled)
        with pytest.raises(ServiceError, match="INVALID_EXCHANGE"):
            await bus.submit(
                actor,
                update(last, 4, Analysis(findings=(Finding(category="unverified", claim="No"),))),
            )
        with pytest.raises(ServiceError, match="INVALID_EXCHANGE"):
            await accepted(seed, bus, root.message, actor, "After stop", 4)


async def test_bus_rejects_unsupported_verdict(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = Verifier.process

    async def unreliable(agent: Verifier, body: VerificationInput, access: Access) -> Verification:
        review = await original(agent, body, access)
        return Verification(
            snapshot_id=review.snapshot_id,
            decisions=tuple(d.model_copy(update={"status": "verified"}) for d in review.decisions),
        )

    monkeypatch.setattr(Verifier, "process", unreliable)
    seed = await setup(app, client, snapshot=snapshot(read_fixture()))
    async with seed.sessions.begin() as db:
        space = seed.workspace(db)
        engine = Delegator(space)
        root = await engine.plan(request(seed), uuid4())
        analysis = await engine.delegate(seed.grant.planner, root.message, assignment(seed))
        task = Task(
            input=VerificationInput(
                snapshot_id=seed.grant.snapshot_id, analysis_id=analysis.result.task_id
            ),
            requirements=Needs(required=(Skill.VERIFY,), tools=("fixture.read",)),
        )
        with pytest.raises(ServiceError, match="INVALID_VERDICT"):
            await engine.delegate(seed.grant.planner, root.message, task)
    async with seed.sessions() as db:
        assert (await seed.workspace(db).workflow()).context_revision == 2
        assert (
            await db.scalar(
                select(AgentMessage).where(
                    AgentMessage.workflow_id == seed.workflow,
                    AgentMessage.message_type == "verification.result",
                )
            )
            is None
        )
