"""Provider-independent agents operating on a narrowly scoped host interface."""

from abc import ABC, abstractmethod
from typing import Protocol
from uuid import UUID

from inferencegrid.errors import ServiceError
from inferencegrid.protocols.agents import (
    INPUTS,
    OUTPUTS,
    Analysis,
    AnalysisInput,
    Finding,
    Output,
    Plan,
    PlanInput,
    Report,
    SynthesisInput,
    Task,
    Verification,
    VerificationInput,
)

from .catalog import (
    PRIMARY,
    AgentInput,
    Capability,
    Contract,
    Definition,
    Role,
    Skill,
    allowed_tools,
    rank,
)
from .context import deny
from .evidence import analyze, verify
from .registry import Registry


class Access(Protocol):
    @property
    def workflow_id(self) -> UUID: ...
    async def read(self, key: UUID) -> Output: ...
    async def files(self) -> dict[str, bytes]: ...


class Agent[I: Contract, O: Contract](ABC):
    """The host supplies scoped reads and commits the validated return value as a patch."""

    role: Role
    input_type: type[I]
    output_type: type[O]

    def __init__(self, definition: Definition):
        if (
            definition.role != self.role
            or INPUTS[self.role] != self.input_type
            or OUTPUTS[self.role] != self.output_type
        ):
            raise deny()
        self.definition = definition

    async def receive(self, task: Task, access: Access) -> O:
        if not rank(self.definition, task.requirements) or type(task.input) is not self.input_type:
            raise deny()
        body = self.input_type.model_validate(task.input)
        return self.output_type.model_validate(await self.process(body, access))

    @abstractmethod
    async def process(self, body: I, access: Access) -> O: ...


class Planner(Agent[PlanInput, Plan]):
    role = Role.PLANNER
    input_type = PlanInput
    output_type = Plan

    async def process(self, body: PlanInput, access: Access) -> Plan:
        if not body.question.strip():
            raise ServiceError(422, "INVALID_REQUEST", "Supply a bounded review question.")
        # A proposal requests capabilities only. The host resolves concrete recipients.
        count = {"analysis": 1, "verification": 2, "report": 3}[body.goal]
        return Plan(steps=(Skill.ANALYZE, Skill.VERIFY, Skill.REPORT)[:count], expand=body.expand)


class Analyst(Agent[AnalysisInput, Analysis]):
    role = Role.ANALYSIS
    input_type = AnalysisInput
    output_type = Analysis

    async def process(self, body: AnalysisInput, access: Access) -> Analysis:
        observations = analyze(await access.files(), access.workflow_id)
        if body.topic in ("architecture", "dependencies"):
            path = "service.ini" if body.topic == "architecture" else "dependencies.txt"
            observations = [f for f in observations if f.evidence and f.evidence.path == path]
        else:
            if body.topic == "performance":
                observations = []
            observations.append(Finding(category="unverified", claim=body.claim))
        return Analysis(findings=tuple(observations))


async def inputs(body: VerificationInput, access: Access) -> Analysis:
    sources = [Analysis.model_validate(await access.read(key)) for key in body.sources]
    return Analysis(findings=tuple(f for source in sources for f in source.findings))


class Verifier(Agent[VerificationInput, Verification]):
    role = Role.VERIFIER
    input_type = VerificationInput
    output_type = Verification

    async def process(self, body: VerificationInput, access: Access) -> Verification:
        source = await inputs(body, access)
        files = await access.files()
        return Verification(
            snapshot_id=body.snapshot_id,
            decisions=tuple(verify(f, files, access.workflow_id) for f in source.findings),
        )


class Synthesizer(Agent[SynthesisInput, Report]):
    role = Role.SYNTHESIS
    input_type = SynthesisInput
    output_type = Report

    async def process(self, body: SynthesisInput, access: Access) -> Report:
        source = await inputs(body, access)
        review = Verification.model_validate(await access.read(body.verification_id))
        if review.snapshot_id != body.snapshot_id:
            raise deny()
        return Report.consolidate(source, review)


class Handler(Protocol):
    async def receive(self, task: Task, access: Access) -> Output: ...


def instantiate(agent: Definition) -> Handler:
    match agent.role:
        case Role.PLANNER:
            return Planner(agent)
        case Role.ANALYSIS:
            return Analyst(agent)
        case Role.VERIFIER:
            return Verifier(agent)
        case Role.SYNTHESIS:
            return Synthesizer(agent)


async def provision(registry: Registry) -> dict[Role, Definition]:
    """Install reserved, read-only definitions in a fresh demonstration account."""
    agents = {}
    for role in Role:
        capabilities: tuple[Capability, ...] = (Capability(capability=PRIMARY[role]),)
        if role == Role.ANALYSIS:
            capabilities += (Capability(capability=Skill.INVENTORY),)
        spec = AgentInput(
            name=f"system.{role.value}",
            description=f"Deterministic fixture {role.value}",
            role=role,
            capabilities=capabilities,
            tool_grants=allowed_tools(role),
        )
        agents[role] = await registry._insert(spec, 1, builtin=True)
    return agents
