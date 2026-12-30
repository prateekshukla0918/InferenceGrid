"""Version 1.0 of the local interaction protocol. No execution attempts are implied."""

import json
from datetime import timedelta
from typing import Annotated, Literal, Self
from uuid import UUID, uuid4

from pydantic import AwareDatetime, Field, model_validator

from inferencegrid.agents.catalog import Contract, Needs, Role, Skill

type Text = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^[^\x00-\x1f]+$")]
type Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
type Revision = Annotated[int, Field(ge=0, strict=True)]


class Source(Contract):
    snapshot_id: Digest


type Topic = Literal["architecture", "dependencies", "performance"]


class PlanInput(Source):
    expand: tuple[Topic, ...] = Field(default=(), max_length=3)
    question: Text
    goal: Literal["analysis", "verification", "report"] = "report"


class AnalysisInput(Source):
    topic: Topic | None = None
    claim: Text


class VerificationInput(Source):
    analysis_id: UUID
    additional: tuple[UUID, ...] = Field(default=(), max_length=11)

    @property
    def sources(self) -> tuple[UUID, ...]:
        return (self.analysis_id, *self.additional)


class SynthesisInput(VerificationInput):
    verification_id: UUID


type Input = PlanInput | AnalysisInput | VerificationInput | SynthesisInput


class Task(Contract):
    requirements: Needs
    input: Input


class Plan(Contract):
    expand: tuple[Topic, ...] = Field(default=(), max_length=3)
    steps: tuple[Skill, ...] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def bounded(self) -> Self:
        if len(set(self.expand)) != len(self.expand):
            raise ValueError("Repeated proposal")
        if self.steps != (Skill.ANALYZE, Skill.VERIFY, Skill.REPORT)[: len(self.steps)]:
            raise ValueError("Unsupported or recursive review")
        return self


class Evidence(Source):
    workflow_id: UUID
    path: Annotated[str, Field(max_length=128, pattern=r"^[A-Za-z0-9_-]+[.][A-Za-z0-9]+$")]
    file_digest: Digest
    start_line: int = Field(ge=1, le=4096, strict=True)
    end_line: int = Field(ge=1, le=4096, strict=True)
    excerpt_digest: Digest
    observation: Text

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.end_line < self.start_line:
            raise ValueError("Reversed evidence span")
        return self


class Finding(Contract):
    id: UUID = Field(default_factory=uuid4)
    category: Literal["observed", "inferred", "unverified"]
    claim: Text
    evidence: Evidence | None = None


class Analysis(Contract):
    findings: tuple[Finding, ...] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len({f.id for f in self.findings}) != len(self.findings):
            raise ValueError("Duplicate finding")
        return self


class Verdict(Contract):
    finding_id: UUID
    status: Literal["verified", "rejected", "insufficient"]
    reason: Text


class Verification(Source):
    decisions: tuple[Verdict, ...] = Field(min_length=1, max_length=12)


class Report(Source):
    verified: tuple[Finding, ...] = Field(max_length=12)
    unresolved: tuple[Finding, ...] = Field(max_length=12)
    mode: Literal["deterministic-rules"] = "deterministic-rules"

    @classmethod
    def consolidate(cls, source: Analysis, review: Verification) -> Self:
        decisions = {d.finding_id: d.status for d in review.decisions}
        if len(decisions) != len(review.decisions) or set(decisions) != {
            f.id for f in source.findings
        }:
            raise ValueError("Incomplete review")
        return cls(
            snapshot_id=review.snapshot_id,
            verified=tuple(f for f in source.findings if decisions[f.id] == "verified"),
            unresolved=tuple(f for f in source.findings if decisions[f.id] != "verified"),
        )


type Output = Plan | Analysis | Verification | Report
INPUTS: dict[Role, type[Input]] = {
    Role.PLANNER: PlanInput,
    Role.ANALYSIS: AnalysisInput,
    Role.VERIFIER: VerificationInput,
    Role.SYNTHESIS: SynthesisInput,
}
OUTPUTS: dict[Role, type[Output]] = {
    Role.PLANNER: Plan,
    Role.ANALYSIS: Analysis,
    Role.VERIFIER: Verification,
    Role.SYNTHESIS: Report,
}


class Delegation(Contract):
    capability: Skill
    depth: int = Field(strict=True, ge=1, le=3)
    task: Task


class Assignment(Contract):
    attempt_id: UUID
    task: Task
    parents: tuple[UUID, ...] = Field(max_length=31)
    depth: int = Field(ge=0, le=3, strict=True)


class Acceptance(Contract):
    context_revision: Revision


class ContextUpdate(Contract):
    base_revision: Revision
    namespace: UUID
    patch: Output


class VerificationRequest(Source):
    finding_refs: tuple[UUID, ...] = Field(min_length=1, max_length=12)


class Failure(Contract):
    code: Literal["AGENT_FAILURE", "TIMEOUT", "INVALID_RESULT", "SOURCE_CHANGED"]
    detail: Literal["Interaction failed."] = "Interaction failed."


class Cancellation(Contract):
    scope: Literal["task", "workflow"]
    reason: Literal["owner", "deadline", "budget"]


class Result(Contract):
    workflow_id: UUID
    task_id: UUID
    agent_id: UUID
    status: Literal["succeeded", "failed"]
    output: Output | None
    evidence: tuple[Evidence, ...] = Field(default=(), max_length=12)
    warnings: tuple[Text, ...] = Field(default=(), max_length=8)
    errors: tuple[Failure, ...] = Field(default=(), max_length=1)
    context_revision: Revision
    completed_at: AwareDatetime

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.status == "succeeded") != (self.output is not None) or bool(self.errors) != (
            self.status == "failed"
        ):
            raise ValueError("Inconsistent agent outcome")
        if self.completed_at.utcoffset() != timedelta(0):
            raise ValueError("Expected UTC")
        if any(e.workflow_id != self.workflow_id for e in self.evidence):
            raise ValueError("Foreign evidence")
        return self


type Kind = Literal[
    "capability.discover",
    "task.delegate",
    "task.assign",
    "task.accept",
    "agent.result",
    "context.update",
    "verification.request",
    "verification.result",
    "agent.failure",
    "cancellation",
]
type Payload = (
    Needs
    | Delegation
    | Assignment
    | Acceptance
    | Result
    | ContextUpdate
    | VerificationRequest
    | Verification
    | Failure
    | Cancellation
)
PAYLOADS: dict[Kind, type[Payload]] = {
    "capability.discover": Needs,
    "task.delegate": Delegation,
    "task.assign": Assignment,
    "task.accept": Acceptance,
    "agent.result": Result,
    "context.update": ContextUpdate,
    "verification.request": VerificationRequest,
    "verification.result": Verification,
    "agent.failure": Failure,
    "cancellation": Cancellation,
}


def canonical(value: Contract) -> bytes:
    return json.dumps(
        value.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode()


class Envelope(Contract):
    message_id: UUID = Field(default_factory=uuid4)
    workflow_id: UUID
    task_id: UUID
    sender_agent_id: UUID
    recipient_agent_id: UUID
    message_type: Kind
    correlation_id: UUID
    causation_id: UUID | None
    protocol_version: Literal["1.0"] = "1.0"
    created_at: AwareDatetime
    deadline: AwareDatetime
    payload: Payload

    @model_validator(mode="after")
    def shape(self) -> Self:
        if type(self.payload) is not PAYLOADS[self.message_type]:
            raise ValueError("Payload does not match message type")
        if (
            self.created_at.utcoffset() != timedelta(0)
            or self.deadline.utcoffset() != timedelta(0)
            or self.deadline <= self.created_at
        ):
            raise ValueError("Invalid UTC delivery interval")
        if self.message_id == self.causation_id:
            raise ValueError("Self-causation")
        if isinstance(self.payload, Result):
            r = self.payload
            if (
                r.agent_id != self.sender_agent_id
                or r.workflow_id != self.workflow_id
                or r.task_id != self.task_id
                or r.status != "succeeded"
                or r.completed_at > self.created_at
            ):
                raise ValueError("Mismatched result binding")
        if len(canonical(self)) > 65536:
            raise ValueError("Envelope exceeds 64 KiB")
        return self


def decode(data: bytes) -> Envelope:
    """Validate wire data before it can reach an authenticated transport."""
    if len(data) > 65536:
        raise ValueError("Envelope exceeds 64 KiB")

    def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate field")
        return obj

    def bounded(value: object, depth: int = 0) -> None:
        if isinstance(value, (dict, list)):
            if depth >= 8:
                raise ValueError("Too many nested containers")
            for child in value.values() if isinstance(value, dict) else value:
                bounded(child, depth + 1)

    try:
        raw = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    except RecursionError:
        raise ValueError("Too many nested containers") from None
    if (
        not isinstance(raw, dict)
        or raw.get("protocol_version") != "1.0"
        or not set(Envelope.model_fields) <= raw.keys()
    ):
        raise ValueError("Incomplete or unsupported envelope")
    bounded(raw)
    return Envelope.model_validate_json(data, strict=True)
