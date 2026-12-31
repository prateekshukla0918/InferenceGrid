"""Durable local routing. The trusted host binds actor identity outside the envelope."""

import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Protocol
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from inferencegrid.errors import ServiceError
from inferencegrid.observability.logging import log_interaction
from inferencegrid.persistence.models import (
    AgentMessage,
    ExecutionAttempt,
    ExecutionEvent,
    TaskDependency,
    Workflow,
    WorkflowTask,
)
from inferencegrid.protocols.agents import (
    INPUTS,
    Acceptance,
    Analysis,
    Assignment,
    Cancellation,
    ContextUpdate,
    Delegation,
    Envelope,
    Failure,
    Finding,
    Plan,
    Report,
    Result,
    SynthesisInput,
    Verification,
    VerificationInput,
    VerificationRequest,
    canonical,
)

from .catalog import PRIMARY, Contract, Definition, Needs, Role, Skill, allowed_tools, rank
from .context import Entry, Grant, Workspace, apply_context, deny
from .evidence import read_fixture, snapshot, verify


class Receipt(Contract):
    message: Envelope
    sequence: int
    replayed: bool


class Transport(Protocol):
    async def submit(self, actor: UUID, message: Envelope) -> Receipt: ...


def invalid() -> ServiceError:
    return ServiceError(409, "INVALID_EXCHANGE", "Message is not permitted at this step.")


def check_delegation(
    row: Workflow,
    grant: Grant,
    agent: Definition,
    body: Delegation,
    root: Result,
    history: list[Envelope],
) -> None:
    # Only the root planner may propose a child. A specialist can never
    # recursively delegate. Derive depth from the accepted parent, not the wire.
    if body.depth != 1 or body.depth > grant.limits.max_depth:
        raise ServiceError(409, "DEPTH_LIMIT", "Delegation depth exceeded.")
    if not isinstance(root.output, Plan) or body.capability not in root.output.steps:
        raise deny()
    task = body.task
    if (
        agent.role == Role.PLANNER
        or PRIMARY[agent.role] != body.capability
        or type(task.input) is not INPUTS[agent.role]
        or task.input.snapshot_id != grant.snapshot_id
        or body.capability not in task.requirements.required
        or not rank(agent, task.requirements)
        or not set(allowed_tools(agent.role)) <= set(task.requirements.tools)
    ):
        raise deny()
    prior = [item.payload for item in history if isinstance(item.payload, Delegation)]
    if len(prior) >= grant.limits.max_tasks or len(row.definition["nodes"]) + len(prior) >= 32:
        raise ServiceError(409, "TASK_LIMIT", "Generated task allowance exhausted.")
    if any(
        other.capability == body.capability and other.task.input == task.input for other in prior
    ):
        raise ServiceError(409, "REPEATED_DELEGATION", "Equivalent assignment already exists.")
    if isinstance(task.input, VerificationInput):
        if task.input.additional:
            raise deny()
        analysis = row.context.get(str(task.input.analysis_id))
        if not analysis or Entry.model_validate(analysis).role != Role.ANALYSIS:
            raise deny()
    if isinstance(task.input, SynthesisInput):
        verified = row.context.get(str(task.input.verification_id))
        if not verified or Entry.model_validate(verified).role != Role.VERIFIER:
            raise deny()
        if not any(
            isinstance(x.payload, Delegation)
            and x.task_id == task.input.verification_id
            and isinstance(x.payload.task.input, VerificationInput)
            and x.payload.task.input.analysis_id == task.input.analysis_id
            for x in history
        ):
            raise deny()


def combined(row: Workflow, body: VerificationInput) -> Analysis:
    findings: list[Finding] = []
    for key in body.sources:
        entry = row.context.get(str(key))
        if not entry or not isinstance(value := Entry.model_validate(entry).value, Analysis):
            raise deny()
        findings.extend(value.findings)
    return Analysis(findings=tuple(findings))


async def confirm_verdicts(row: Workflow, proposal: object, review: Verification) -> None:
    # A well-formed verdict alone cannot promote an unsupported claim.
    # This local profile can recheck the two bounded files at admission.
    if not isinstance(proposal, Delegation | Assignment) or not isinstance(
        proposal.task.input, VerificationInput
    ):
        raise invalid()
    source = combined(row, proposal.task.input)
    if not isinstance(source, Analysis):
        raise invalid()
    try:
        files = await asyncio.to_thread(read_fixture)
    except (OSError, UnicodeError, ServiceError):
        raise ServiceError(409, "SOURCE_CHANGED", "Cannot confirm source.") from None
    if snapshot(files) != review.snapshot_id:
        raise ServiceError(409, "SOURCE_CHANGED", "Pinned source changed.")
    expected = {f.id: verify(f, files, row.id).status for f in source.findings}
    if any(expected.get(d.finding_id) != d.status for d in review.decisions):
        raise ServiceError(409, "INVALID_VERDICT", "Verdict conflicts with source evidence.")


async def validate_route(
    row: Workflow,
    grant: Grant,
    sender: Definition,
    recipient: Definition,
    message: Envelope,
    history: list[Envelope],
) -> int:
    payload = message.payload
    planner = grant.planner
    if isinstance(payload, Assignment):
        if (
            not row.start_key
            or sender.id != planner
            or type(payload.task.input) is not INPUTS[recipient.role]
            or payload.task.input.snapshot_id != grant.snapshot_id
            or not rank(recipient, payload.task.requirements)
            or not set(allowed_tools(recipient.role)) <= set(payload.task.requirements.tools)
            or payload.depth > grant.limits.max_depth
            or any(m.task_id == message.task_id for m in history)
        ):
            raise deny()
        parents = [
            m for m in history if m.task_id in payload.parents and isinstance(m.payload, Result)
        ]
        if (
            len(parents) != len(payload.parents)
            or len(set(payload.parents)) != len(payload.parents)
            or message.causation_id != (parents[-1].message_id if parents else None)
            or any(m.correlation_id != message.correlation_id for m in parents)
        ):
            raise invalid()
        return payload.depth
    if isinstance(payload, Needs):
        if (
            history
            or message.causation_id
            or sender.id != planner
            or recipient.id != planner
            or payload.required != (Skill.PLAN,)
            or not rank(recipient, payload)
        ):
            raise deny()
        return 0
    parent = next((m for m in history if m.message_id == message.causation_id), None)
    if (
        not parent
        or parent.correlation_id != message.correlation_id
        or message.deadline > parent.deadline
        or message.created_at < parent.created_at
    ):
        raise invalid()
    if any(isinstance(m.payload, Cancellation) and m.payload.scope == "workflow" for m in history):
        raise invalid()
    chain = [m for m in history if m.task_id == message.task_id]
    if isinstance(payload, Delegation):
        if (
            sender.id != planner
            or parent.sender_agent_id != planner
            or not isinstance(parent.payload, Result)
            or chain
        ):
            raise deny()
        check_delegation(row, grant, recipient, payload, parent.payload, history)
        return payload.depth
    if (
        not chain
        or parent != chain[-1]
        or isinstance(parent.payload, (Failure, Cancellation, Result))
    ):
        raise invalid()
    assigned = chain[0].recipient_agent_id
    initial = chain[0].payload
    depth = initial.depth if isinstance(initial, Assignment) else int(assigned != planner)
    if isinstance(payload, (Cancellation, VerificationRequest)):
        if sender.id != planner or recipient.id != assigned:
            raise deny()
    elif sender.id != assigned or recipient.id != planner:
        raise deny()
    match payload:
        case Acceptance():
            if (
                not isinstance(parent.payload, Delegation | Assignment)
                or payload.context_revision != row.context_revision
            ):
                raise invalid()
        case VerificationRequest():
            first = chain[0].payload
            if (
                not isinstance(parent.payload, Acceptance)
                or recipient.role != Role.VERIFIER
                or not isinstance(first, Delegation | Assignment)
            ):
                raise invalid()
            task = first.task.input
            if not isinstance(task, VerificationInput) or payload.snapshot_id != grant.snapshot_id:
                raise deny()
            analysis = combined(row, task)
            if (
                not isinstance(analysis, Analysis)
                or tuple(f.id for f in analysis.findings) != payload.finding_refs
            ):
                raise deny()
        case Verification():
            if (
                not isinstance(parent.payload, VerificationRequest)
                or payload.snapshot_id != grant.snapshot_id
            ):
                raise invalid()
            ids = [d.finding_id for d in payload.decisions]
            if len(ids) != len(set(ids)) or set(ids) != set(parent.payload.finding_refs):
                raise invalid()
            await confirm_verdicts(row, chain[0].payload, payload)
        case ContextUpdate():
            if payload.namespace != message.task_id:
                raise deny()
            expected = {
                Role.PLANNER: "task.accept" if row.start_key else "capability.discover",
                Role.VERIFIER: "verification.result",
            }.get(sender.role, "task.accept")
            if parent.message_type != expected or (
                sender.role == Role.VERIFIER and payload.patch != parent.payload
            ):
                raise invalid()
            # Only a report derived from the two assigned context entries can be published.
            if isinstance(payload.patch, Report):
                proposal = chain[0].payload
                if not isinstance(proposal, Delegation | Assignment) or not isinstance(
                    proposal.task.input, SynthesisInput
                ):
                    raise deny()
                inputs = proposal.task.input
                source = combined(row, inputs)
                review = Entry.model_validate(row.context[str(inputs.verification_id)]).value
                if (
                    not isinstance(source, Analysis)
                    or not isinstance(review, Verification)
                    or payload.patch != Report.consolidate(source, review)
                ):
                    raise deny()
        case Result():
            if (
                not isinstance(parent.payload, ContextUpdate)
                or payload.output != parent.payload.patch
                or payload.context_revision != row.context_revision
            ):
                raise invalid()
            references = (
                tuple(f.evidence for f in payload.output.findings if f.evidence)
                if isinstance(payload.output, Analysis)
                else ()
            )
            if payload.evidence != references:
                raise deny()
        case Failure() | Cancellation():
            if isinstance(parent.payload, ContextUpdate):
                raise invalid()
        case _:
            raise invalid()
    return depth


class LocalBus:
    def __init__(self, workspace: Workspace, *, attempt: UUID | None = None):
        self.attempt = attempt
        self.workspace = workspace

    async def submit(self, actor: UUID, message: Envelope) -> Receipt:
        # Preserve atomicity even when an enclosing coordinator catches a policy
        # rejection and continues the transaction to record a failure.
        async with self.workspace.db.begin_nested():
            return await self._deliver(actor, message)

    async def _deliver(self, actor: UUID, message: Envelope) -> Receipt:
        start = monotonic()
        try:
            message = Envelope.model_validate(message)
        except ValidationError:
            raise ServiceError(422, "INVALID_MESSAGE", "Invalid message envelope.") from None
        space = self.workspace
        if actor != message.sender_agent_id or message.workflow_id != space.id:
            raise deny()
        row = await space.workflow(lock=True)
        grant = space.grant(row)
        generation = 0
        if row.start_key:
            # An admitted run has a separate host-only authority. Legacy direct submissions
            # cannot write into it, even with a previously valid participant UUID.
            attempt = await space.db.get(ExecutionAttempt, self.attempt) if self.attempt else None
            assigned = await space.db.get(WorkflowTask, message.task_id)
            if (
                row.state != "RUNNING"
                or not attempt
                or not assigned
                or assigned.workflow_id != row.id
                or attempt.state != "RUNNING"
                or attempt.task_id != assigned.id
                or assigned.state != "RUNNING"
                or attempt.generation != assigned.generation
                or (
                    attempt.lease_until is not None
                    and await space.db.scalar(select(func.clock_timestamp() >= attempt.lease_until))
                )
                or message.deadline != attempt.deadline
                or message.correlation_id != row.trace_id
                or isinstance(message.payload, Needs | Delegation)
            ):
                raise deny()
            generation = attempt.generation
            if isinstance(message.payload, Assignment):
                parents = tuple(
                    await space.db.scalars(
                        select(TaskDependency.parent_id)
                        .where(
                            TaskDependency.workflow_id == row.id,
                            TaskDependency.child_id == assigned.id,
                        )
                        .order_by(TaskDependency.parent_id)
                    )
                )
                if (
                    message.payload.attempt_id != attempt.id
                    or message.recipient_agent_id != assigned.agent_id
                    or message.payload.depth != assigned.depth
                    or message.payload.parents != parents
                    or message.payload.task.model_dump(mode="json") != assigned.spec["task"]
                ):
                    raise deny()
        sender = await space.participant(grant, actor)
        recipient = await space.participant(grant, message.recipient_agent_id)
        digest = hashlib.sha256(canonical(message)).hexdigest()
        rows = (
            await space.db.scalars(
                select(AgentMessage)
                .where(AgentMessage.workflow_id == space.id, AgentMessage.owner_id == space.owner)
                .order_by(AgentMessage.seq)
            )
        ).all()
        # At most 64 receipts per local collaboration. Checking replay first
        # avoids charging another slot or applying a context update twice.
        for previous in rows:
            if previous.message_id == message.message_id:
                if previous.digest != digest:
                    raise ServiceError(409, "MESSAGE_CONFLICT", "Message identifier already used.")
                return Receipt(message=message, sequence=previous.seq, replayed=True)
        now = datetime.now(UTC)
        if (
            message.deadline <= now
            or message.deadline > grant.deadline
            or message.created_at > now + timedelta(seconds=5)
        ):
            raise ServiceError(409, "DEADLINE_EXCEEDED", "Invalid delivery window.")
        if len(rows) >= grant.limits.max_messages:
            raise ServiceError(409, "MESSAGE_LIMIT", "Message allowance exhausted.")
        # A retried assignment starts a fresh chain. Retain every receipt
        # for audit and quota, but never accept a previous attempt's cause.
        history = [
            Envelope.model_validate(item, from_attributes=True)
            for item in rows
            if item.task_id != message.task_id or item.generation == generation
        ]
        if (
            isinstance(message.payload, ContextUpdate)
            and message.payload.base_revision != row.context_revision
        ):
            raise ServiceError(409, "STALE_CONTEXT", "Refresh context before updating.")
        depth = await validate_route(row, grant, sender, recipient, message, history)
        if datetime.now(UTC) >= message.deadline:
            raise ServiceError(409, "DEADLINE_EXCEEDED", "Task deadline elapsed.")
        seq = row.event_seq + 1
        values = message.model_dump(exclude={"payload"})
        saved = await space.db.scalar(
            insert(AgentMessage)
            .values(
                **values,
                generation=generation,
                payload=message.payload.model_dump(mode="json"),
                seq=seq,
                owner_id=space.owner,
                digest=digest,
            )
            .on_conflict_do_nothing()
            .returning(AgentMessage.message_id)
        )
        if saved is None:
            raise ServiceError(409, "MESSAGE_CONFLICT", "Message identifier or step already used.")
        if isinstance(message.payload, ContextUpdate):
            apply_context(row, sender, message.payload, grant)
        row.event_seq = seq
        duration = round((monotonic() - start) * 1000, 3)
        kind = "agent." + message.message_type.removeprefix("agent.")
        failure = message.payload.code if isinstance(message.payload, Failure) else None
        metadata = {
            "agent_id": str(actor),
            "recipient_id": str(recipient.id),
            "message_id": str(saved),
            "task_id": str(message.task_id),
            "depth": depth,
            "context_revision": row.context_revision,
            "duration_ms": duration,
            "failure_code": failure,
        }
        space.db.add(
            ExecutionEvent(
                workflow_id=row.id,
                seq=seq,
                kind=kind,
                correlation_id=message.correlation_id,
                data=metadata,
            )
        )
        await space.db.flush()
        log_interaction(
            workflow_id=row.id,
            agent_id=actor,
            message_id=saved,
            correlation=message.correlation_id,
            kind=kind,
            depth=depth,
            version=row.context_revision,
            duration_ms=duration,
            outcome="failed" if failure else "accepted",
            reason=failure,
        )
        return Receipt(message=message, sequence=seq, replayed=False)
