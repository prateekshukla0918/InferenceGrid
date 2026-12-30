"""A bounded, in-process exchange. The host controls selection, identity and effects."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from uuid import UUID, uuid4

from pydantic import ValidationError

from inferencegrid.errors import ServiceError
from inferencegrid.observability.logging import log_interaction
from inferencegrid.protocols.agents import (
    Acceptance,
    Analysis,
    ContextUpdate,
    Delegation,
    Envelope,
    Failure,
    Kind,
    Output,
    Payload,
    PlanInput,
    Result,
    Task,
    Verification,
    VerificationInput,
    VerificationRequest,
)

from .builtins import instantiate
from .bus import LocalBus, Transport
from .catalog import PRIMARY, Definition, Needs, Role, Skill
from .context import Grant, Workspace, deny
from .evidence import read_fixture, snapshot


@dataclass(frozen=True)
class Exchange:
    message: Envelope
    result: Result


class AssignedAccess:
    def __init__(self, space: Workspace, agent: Definition, task: Task):
        self._space = space
        self._agent = agent
        self._task = task
        self.workflow_id = space.id

    async def read(self, key: UUID) -> Output:
        return (await self._space.read(self._agent.id, key)).value

    async def files(self) -> dict[str, bytes]:
        return await approved_files(self._agent, self._task)


async def approved_files(agent: Definition, task: Task) -> dict[str, bytes]:
    if "fixture.read" not in agent.tool_grants or "fixture.read" not in task.requirements.tools:
        raise deny()
    files = await asyncio.to_thread(read_fixture)
    if snapshot(files) != task.input.snapshot_id:
        raise ServiceError(409, "SOURCE_CHANGED", "Pinned source changed.")
    return files


class Delegator:
    def __init__(self, space: Workspace, transport: Transport | None = None):
        self.space = space
        self.transport = transport or LocalBus(space)

    async def _choose(self, needs: Needs, grant: Grant, correlation: UUID) -> Definition:
        started = monotonic()
        match = await self.space.registry.select(needs, members=grant.members)
        log_interaction(
            workflow_id=self.space.id,
            agent_id=match.agent_id if match else grant.planner,
            message_id=None,
            correlation=correlation,
            kind="agent.selection",
            depth=0 if Skill.PLAN in needs.required else 1,
            version=(await self.space.workflow()).context_revision,
            duration_ms=(monotonic() - started) * 1000,
            outcome="selected" if match else "unavailable",
            reason=None if match else "NO_ELIGIBLE_AGENT",
        )
        if match is None:
            raise ServiceError(
                409, "NO_ELIGIBLE_AGENT", "No authorized agent can perform this task."
            )
        return await self.space.participant(grant, match.agent_id)

    async def plan(self, request: PlanInput, correlation: UUID) -> Exchange:
        grant = self.space.grant(await self.space.workflow())
        if request.snapshot_id != grant.snapshot_id or not request.question.strip():
            raise deny()
        task = Task(input=request, requirements=Needs(required=(Skill.PLAN,)))
        return await self._request(task, grant, correlation, None)

    async def delegate(self, actor: UUID, parent: Envelope, task: Task) -> Exchange:
        grant = self.space.grant(await self.space.workflow())
        if (
            actor != grant.planner
            or parent.workflow_id != self.space.id
            or parent.sender_agent_id != actor
            or parent.message_type != "agent.result"
        ):
            raise deny()
        return await self._request(Task.model_validate(task), grant, parent.correlation_id, parent)

    async def _request(
        self, task: Task, grant: Grant, correlation: UUID, parent: Envelope | None
    ) -> Exchange:
        deadline = min(grant.deadline, parent.deadline) if parent else grant.deadline
        if deadline <= datetime.now(UTC):
            raise ServiceError(409, "DEADLINE_EXCEEDED", "Task deadline elapsed.")
        agent = await self._choose(task.requirements, grant, correlation)
        task_id = uuid4()
        started = monotonic()
        depth = int(parent is not None)

        async def send(
            sender: UUID, recipient: UUID, kind: Kind, payload: Payload, cause: Envelope | None
        ) -> Envelope:
            now = datetime.now(UTC)
            if now >= deadline:
                raise ServiceError(409, "DEADLINE_EXCEEDED", "Task deadline elapsed.")
            message = Envelope(
                workflow_id=self.space.id,
                task_id=task_id,
                sender_agent_id=sender,
                recipient_agent_id=recipient,
                message_type=kind,
                correlation_id=correlation,
                causation_id=cause.message_id if cause else None,
                created_at=now,
                deadline=deadline,
                payload=payload,
            )
            receipt = await self.transport.submit(sender, message)
            if receipt.replayed:
                raise ServiceError(409, "ALREADY_DELIVERED", "Interaction already delivered.")
            return receipt.message

        if parent is None:
            latest = await send(
                grant.planner, agent.id, "capability.discover", task.requirements, None
            )
        else:
            proposal = Delegation(capability=PRIMARY[agent.role], depth=depth, task=task)
            delivery = await send(grant.planner, agent.id, "task.delegate", proposal, parent)
            if not isinstance(delivery.payload, Delegation):
                raise deny()
            task = delivery.payload.task
            latest = await send(
                agent.id,
                grant.planner,
                "task.accept",
                Acceptance(context_revision=(await self.space.workflow()).context_revision),
                delivery,
            )
        access = AssignedAccess(self.space, agent, task)
        if agent.role == Role.VERIFIER and isinstance(task.input, VerificationInput):
            source = Analysis.model_validate(await access.read(task.input.analysis_id))
            latest = await send(
                grant.planner,
                agent.id,
                "verification.request",
                VerificationRequest(
                    snapshot_id=grant.snapshot_id, finding_refs=tuple(f.id for f in source.findings)
                ),
                latest,
            )

        revision = (await self.space.workflow()).context_revision
        failure = None
        try:
            async with asyncio.timeout(
                min(agent.config.timeout_seconds, (deadline - datetime.now(UTC)).total_seconds())
            ):
                output = await instantiate(agent).receive(task, access)
        except TimeoutError:
            failure = Failure(code="TIMEOUT")
        except ValidationError:
            failure = Failure(code="INVALID_RESULT")
        except ServiceError as exc:
            failure = Failure(
                code="SOURCE_CHANGED" if exc.code == "SOURCE_CHANGED" else "AGENT_FAILURE"
            )
        except Exception:
            # Adapter failures may include private text. Persist a bounded code only.
            failure = Failure(code="AGENT_FAILURE")

        if failure:
            latest = await send(agent.id, grant.planner, "agent.failure", failure, latest)
            result = Result(
                workflow_id=self.space.id,
                task_id=task_id,
                agent_id=agent.id,
                status="failed",
                output=None,
                errors=(failure,),
                context_revision=revision,
                completed_at=datetime.now(UTC),
            )
        else:
            # Never publish partial context if validating a subsequent receipt fails.
            async with self.space.db.begin_nested():
                if isinstance(output, Verification):
                    latest = await send(
                        agent.id, grant.planner, "verification.result", output, latest
                    )
                latest = await send(
                    agent.id,
                    grant.planner,
                    "context.update",
                    ContextUpdate(base_revision=revision, namespace=task_id, patch=output),
                    latest,
                )
                evidence = (
                    tuple(f.evidence for f in output.findings if f.evidence)
                    if isinstance(output, Analysis)
                    else ()
                )
                result = Result(
                    workflow_id=self.space.id,
                    task_id=task_id,
                    agent_id=agent.id,
                    status="succeeded",
                    output=output,
                    evidence=evidence,
                    context_revision=revision + 1,
                    completed_at=datetime.now(UTC),
                )
                latest = await send(agent.id, grant.planner, "agent.result", result, latest)
        log_interaction(
            workflow_id=self.space.id,
            agent_id=agent.id,
            message_id=latest.message_id,
            correlation=correlation,
            kind="agent.interaction",
            depth=depth,
            version=result.context_revision,
            duration_ms=(monotonic() - started) * 1000,
            outcome=result.status,
            reason=failure.code if failure else None,
        )
        return Exchange(latest, result)
