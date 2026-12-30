"""Server-owned role definitions. Registration can narrow, never extend, a role."""

from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")


class Role(StrEnum):
    PLANNER = "planner"
    ANALYSIS = "analysis"
    VERIFIER = "verifier"
    SYNTHESIS = "synthesis"


class Skill(StrEnum):
    PLAN = "workflow.plan"
    ANALYZE = "analysis.text"
    INVENTORY = "repository.inventory"
    VERIFY = "evidence.verify"
    REPORT = "report.compose"


type Tool = Literal["fixture.read"]
type Scope = Literal["fixture", "metadata"]
type Label = Annotated[
    str, Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9_. -]*$")
]
PRIMARY = {
    Role.PLANNER: Skill.PLAN,
    Role.ANALYSIS: Skill.ANALYZE,
    Role.VERIFIER: Skill.VERIFY,
    Role.SYNTHESIS: Skill.REPORT,
}
SCHEMAS = {
    Role.PLANNER: ("PlanInput", "Plan"),
    Role.ANALYSIS: ("AnalysisInput", "Analysis"),
    Role.VERIFIER: ("VerificationInput", "Verification"),
    Role.SYNTHESIS: ("SynthesisInput", "Report"),
}


def allowed_tools(role: Role) -> tuple[Tool, ...]:
    return ("fixture.read",) if role in (Role.ANALYSIS, Role.VERIFIER) else ()


class Settings(Contract):
    priority: int = Field(default=0, strict=True, ge=0, le=100)
    timeout_seconds: int = Field(default=10, strict=True, ge=1, le=120)
    scope: Scope = "fixture"
    available: StrictBool = True


class Constraints(Contract):
    scope: Scope = "fixture"


class Capability(Contract):
    capability: Skill
    version: int = Field(default=1, strict=True, ge=1, le=1)
    constraints: Constraints = Constraints()


class AgentInput(Contract):
    name: Label
    description: str = Field(default="", max_length=256, pattern=r"^[^\x00]*$")
    role: Role
    config: Settings = Settings()
    capabilities: tuple[Capability, ...] = Field(min_length=1, max_length=5)
    tool_grants: tuple[Tool, ...] = Field(default=(), max_length=1)
    enabled: StrictBool = True

    @model_validator(mode="after")
    def validate_policy(self) -> Self:
        names = {item.capability for item in self.capabilities}
        allowed = {PRIMARY[self.role]}
        if self.role == Role.ANALYSIS:
            allowed.add(Skill.INVENTORY)
        if (
            len(names) != len(self.capabilities)
            or not names <= allowed
            or PRIMARY[self.role] not in names
        ):
            raise ValueError("Duplicate, missing or unsupported capability for role")
        if any(item.constraints.scope != self.config.scope for item in self.capabilities):
            raise ValueError("Capability scope differs from configuration")
        if self.tool_grants and (
            self.config.scope != "fixture"
            or not set(self.tool_grants) <= set(allowed_tools(self.role))
        ):
            raise ValueError("Tool outside role policy")
        return self


class AgentPatch(Contract):
    description: str | None = None
    config: Settings | None = None
    capabilities: tuple[Capability, ...] | None = None
    tool_grants: tuple[Tool, ...] | None = None
    enabled: StrictBool | None = None

    @model_validator(mode="after")
    def nonempty(self) -> Self:
        if not self.model_fields_set or any(
            getattr(self, key) is None for key in self.model_fields_set
        ):
            raise ValueError("Supply at least one non-null change")
        return self


class Definition(AgentInput):
    id: UUID
    version: int
    builtin: bool
    current: bool
    protocol_version: Literal["1.0"] = "1.0"
    input_schema: str
    output_schema: str

    @property
    def available(self) -> bool:
        return self.enabled and self.current and self.config.available


class Needs(Contract):
    required: tuple[Skill, ...] = Field(min_length=1, max_length=5)
    optional: tuple[Skill, ...] = Field(default=(), max_length=5)
    tools: tuple[Tool, ...] = Field(default=(), max_length=1)
    scope: Scope = "fixture"

    @model_validator(mode="after")
    def distinct(self) -> Self:
        all_skills = self.required + self.optional
        if len(set(all_skills)) != len(all_skills):
            raise ValueError("Requirements must be distinct")
        return self


class Match(Contract):
    agent_id: UUID
    version: int
    required: tuple[Skill, ...]
    matched_optional: tuple[Skill, ...]
    priority: int
    scope: Scope
    tools: tuple[Tool, ...]


def rank(agent: Definition, needs: Needs) -> Match | None:
    skills = {c.capability for c in agent.capabilities}
    if (
        not agent.available
        or agent.config.scope != needs.scope
        or not set(needs.required) <= skills
        or not set(needs.tools) <= set(agent.tool_grants)
    ):
        return None
    return Match(
        agent_id=agent.id,
        version=agent.version,
        required=needs.required,
        matched_optional=tuple(c for c in needs.optional if c in skills),
        priority=agent.config.priority,
        scope=needs.scope,
        tools=needs.tools,
    )


def order(match: Match) -> tuple[int, int, UUID]:
    # Stable across SQL plans and registration order, including equal-priority candidates.
    return (-len(match.matched_optional), -match.priority, match.agent_id)
