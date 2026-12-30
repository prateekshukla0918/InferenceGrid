"""Short database exchanges surround, but never span, an agent invocation."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select

from inferencegrid.agents.bus import LocalBus
from inferencegrid.agents.catalog import Definition
from inferencegrid.agents.context import Workspace, deny
from inferencegrid.agents.delegation import approved_files
from inferencegrid.errors import ServiceError
from inferencegrid.persistence.models import AgentMessage, TaskDependency, Workflow
from inferencegrid.protocols.agents import (
    Acceptance,
    Analysis,
    Assignment,
    ContextUpdate,
    Envelope,
    Kind,
    Output,
    Payload,
    Result,
    SynthesisInput,
    Verification,
    VerificationInput,
    VerificationRequest,
)

from .admission import Spec


@dataclass(frozen=True)
class Ticket:
    workflow: UUID
    owner: UUID
    spec: Spec
    attempt: UUID
    deadline: datetime
    generation: int
    worker: UUID | None = None
    inference: bool = False


@dataclass(frozen=True)
class Invocation:
    ticket: Ticket
    agent: Definition
    values: dict[UUID, Output]
    revision: int
    last: UUID

    @property
    def workflow_id(self) -> UUID:
        return self.ticket.workflow

    async def read(self, key: UUID) -> Output:
        if key not in self.values:
            raise deny()
        return self.values[key]

    async def files(self) -> dict[str, bytes]:
        return await approved_files(self.agent, self.ticket.spec.task)


class Exchange:
    def __init__(self, space: Workspace, row: Workflow, ticket: Ticket):
        self.bus = LocalBus(space, attempt=ticket.attempt)
        self.row = row
        self.space = space
        self.ticket = ticket
        self.grant = space.grant(row)

    async def send(
        self, kind: Kind, payload: Payload, parent: UUID | None, *, outbound: bool = False
    ) -> UUID:
        t = self.ticket
        now = datetime.now(UTC)
        if now >= t.deadline or self.row.trace_id is None:
            raise ServiceError(409, "DEADLINE_EXCEEDED", "Assignment elapsed.")
        agent, planner = t.spec.agent, self.grant.planner
        sender, recipient = (planner, agent) if outbound else (agent, planner)
        message = Envelope(
            workflow_id=t.workflow,
            task_id=t.spec.id,
            sender_agent_id=sender,
            recipient_agent_id=recipient,
            message_type=kind,
            correlation_id=self.row.trace_id,
            causation_id=parent,
            created_at=now,
            deadline=t.deadline,
            payload=payload,
        )
        receipt = await self.bus.submit(sender, message)
        return receipt.message.message_id

    async def inputs(self) -> tuple[Definition, dict[UUID, Output]]:
        t = self.ticket
        spec = t.spec
        task = spec.task
        picked = await self.space.registry.select(
            task.requirements, members=frozenset({spec.agent}) & self.grant.members
        )
        if not picked:
            raise ServiceError(409, "NO_ELIGIBLE_AGENT", "Assigned agent unavailable.")
        agent = await self.space.participant(self.grant, picked.agent_id)
        # Snapshot only the immutable namespaces this role can read.
        values: dict[UUID, Output] = {}
        if isinstance(task.input, VerificationInput):
            for key in task.input.sources:
                values[key] = (await self.space.read(agent.id, key)).value
            if isinstance(task.input, SynthesisInput):
                key = task.input.verification_id
                values[key] = (await self.space.read(agent.id, key)).value
        return agent, values

    async def prepare(self) -> Invocation:
        t = self.ticket
        spec = t.spec
        task = spec.task
        agent, values = await self.inputs()
        parents = tuple(
            await self.space.db.scalars(
                select(TaskDependency.parent_id)
                .where(TaskDependency.workflow_id == t.workflow, TaskDependency.child_id == spec.id)
                .order_by(TaskDependency.parent_id)
            )
        )
        cause = await self.space.db.scalar(
            select(AgentMessage.message_id)
            .where(
                AgentMessage.workflow_id == t.workflow,
                AgentMessage.task_id.in_(parents),
                AgentMessage.message_type == "agent.result",
            )
            .order_by(AgentMessage.seq.desc())
            .limit(1)
        )
        last = await self.send(
            "task.assign",
            Assignment(attempt_id=t.attempt, task=task, parents=parents, depth=spec.depth),
            cause,
            outbound=True,
        )
        revision = self.row.context_revision
        last = await self.send("task.accept", Acceptance(context_revision=revision), last)
        if isinstance(task.input, VerificationInput) and not isinstance(task.input, SynthesisInput):
            refs = tuple(
                f.id
                for key in task.input.sources
                for f in Analysis.model_validate(values[key]).findings
            )
            last = await self.send(
                "verification.request",
                VerificationRequest(snapshot_id=self.grant.snapshot_id, finding_refs=refs),
                last,
                outbound=True,
            )
        return Invocation(t, agent, values, revision, last)

    async def publish(self, inv: Invocation, output: Output) -> Result:
        t = self.ticket
        revision = self.row.context_revision
        if revision != inv.revision:
            # Only rebase a disjoint append and only if every scoped read is unchanged.
            if str(t.spec.id) in self.row.context or revision < inv.revision:
                raise ServiceError(409, "STALE_CONTEXT", "Concurrent modification.")
            for key, previous in inv.values.items():
                if (await self.space.read(inv.agent.id, key)).value != previous:
                    raise ServiceError(409, "STALE_CONTEXT", "Concurrent modification.")
        last = inv.last
        if isinstance(output, Verification):
            last = await self.send("verification.result", output, last)
        last = await self.send(
            "context.update",
            ContextUpdate(base_revision=revision, namespace=t.spec.id, patch=output),
            last,
        )
        references = (
            tuple(f.evidence for f in output.findings if f.evidence)
            if isinstance(output, Analysis)
            else ()
        )
        result = Result(
            workflow_id=t.workflow,
            task_id=t.spec.id,
            agent_id=t.spec.agent,
            status="succeeded",
            output=output,
            evidence=references,
            context_revision=revision + 1,
            completed_at=datetime.now(UTC),
        )
        await self.send("agent.result", result, last)
        return result
