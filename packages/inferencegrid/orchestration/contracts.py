import math
import re
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    field_validator,
    model_validator,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
Name = Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=r"^[^\x00-\x1F]+$")]
Mode = Literal["test", "ollama", "groq"]
Policy = Literal["fail_fast", "continue_independent"]


def validate_input(value: JsonValue, depth: int = 0) -> None:
    if depth > 8:
        raise ValueError("Input is too deeply nested")
    if isinstance(value, dict):
        for key, item in value.items():
            if "\x00" in key:
                raise ValueError("Invalid input key")
            if key == "snapshot_id" and (
                not isinstance(item, str)
                or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}", item)
            ):
                raise ValueError("An opaque snapshot reference is required")
            validate_input(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            validate_input(item, depth + 1)
    elif isinstance(value, str) and "\x00" in value:
        raise ValueError("Invalid input string")
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Expected a finite number")


class Node(StrictModel):
    key: Key
    agent_id: UUID
    capability: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,99}$")
    priority: int = Field(strict=True, ge=0, le=100)
    input: dict[str, JsonValue]
    timeout_seconds: int = Field(120, ge=1, le=120, strict=True)

    @field_validator("input")
    @classmethod
    def bounded(cls, data: dict[str, JsonValue]) -> dict[str, JsonValue]:
        validate_input(data)
        return data


class Edge(StrictModel):
    parent: Key
    child: Key


class Graph(StrictModel):
    nodes: list[Node] = Field(min_length=1, max_length=32)
    edges: list[Edge] = Field(max_length=496)

    @model_validator(mode="after")
    def check_references(self) -> Self:
        keys = {node.key for node in self.nodes}
        if len(keys) != len(self.nodes):
            raise ValueError("Duplicate node")
        seen = set()
        for edge in self.edges:
            pair = (edge.parent, edge.child)
            if edge.parent == edge.child or not set(pair) <= keys or pair in seen:
                raise ValueError("Invalid edge")
            seen.add(pair)
        return self


class Limits(StrictModel):
    concurrency: int = Field(2, ge=1, le=4, strict=True)
    timeout_seconds: int = Field(600, ge=1, le=600, strict=True)
    token_budget: int = Field(16384, ge=1, le=16384, strict=True)


class Draft(StrictModel):
    name: Name
    graph: Graph
    provider_mode: Mode
    failure_policy: Policy = "fail_fast"
    limits: Limits = Field(default_factory=Limits)


class DraftPatch(StrictModel):
    name: Name | None = None
    graph: Graph | None = None
    provider_mode: Mode | None = None
    failure_policy: Policy | None = None
    limits: Limits | None = None

    @model_validator(mode="after")
    def valid_patch(self) -> Self:
        if not self.model_fields_set or any(
            getattr(self, k) is None for k in self.model_fields_set
        ):
            raise ValueError("Supply at least one non-null draft field")
        return self
