"""Operator-supplied allowlist, artifact probes and deterministic routing."""

from typing import Literal, Self

import httpx
from pydantic import Field, model_validator

from inferencegrid.agents.catalog import Contract

type Capability = Literal["extract", "recommend"]
type Policy = Literal["latency", "cost"]


class Model(Contract):
    name: str = Field(pattern=r"^[a-zA-Z0-9_.-]+:[a-zA-Z0-9_.-]+$", max_length=100)
    provider: Literal["test", "ollama", "groq"]
    version: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,80}$")
    capabilities: tuple[Capability, ...] = Field(min_length=1, max_length=2)
    context: int = Field(default=2048, ge=512, le=8192)
    memory_mib: int = Field(ge=1, le=65536)
    latency_ms: int = Field(ge=0, le=120000)
    cost_units: int = Field(default=0, ge=0, le=10**6)
    enabled: bool = True

    @model_validator(mode="after")
    def pinned(self) -> Self:
        if self.provider == "ollama" and (
            len(self.version) != 64
            or any(c not in "0123456789abcdef" for c in self.version)
            or self.name.endswith(("-cloud", ":cloud"))
        ):
            raise ValueError("Use a local model tag and its full SHA-256 manifest digest")
        return self


GROQ_MODEL = Model(
    name="groq:gpt-oss-20b",
    provider="groq",
    version="gpt-oss-20b",
    capabilities=("extract", "recommend"),
    context=1536,
    memory_mib=1,
    latency_ms=0,
)


async def health(models: tuple[Model, ...], client: httpx.AsyncClient) -> dict[str, str]:
    installed: dict[str, str] = {}
    reachable = True
    if any(m.enabled and m.provider == "ollama" for m in models):
        try:
            response = await client.get("/api/tags", timeout=2)
            installed = {
                item["name"]: item["digest"]
                for item in response.raise_for_status().json()["models"]
                if item.get("size", 0) > 0 and not item.get("remote_host")
            }
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
            reachable = False
    statuses = {}
    for m in models:
        if not m.enabled:
            status = "disabled"
        elif m.provider == "groq":
            status = "configured"
        elif m.provider == "test":
            status = "healthy"
        elif not reachable:
            status = "unavailable"
        elif m.name not in installed:
            status = "missing"
        elif installed[m.name] != m.version:
            status = "revision_mismatch"
        else:
            status = "healthy"
        statuses[m.name] = status
    return statuses


def route(
    models: tuple[Model, ...],
    statuses: dict[str, str],
    *,
    mode: str,
    capability: Capability,
    minimum: int,
    memory_mib: int,
    policy: Policy,
    excluded: str | None = None,
) -> tuple[Model | None, dict[str, str]]:
    decisions = {}
    eligible = []
    for m in models:
        if m.provider != mode:
            continue
        if m.version == excluded:
            reason = "already_tried"
        elif not m.enabled or statuses.get(m.name) != (
            "configured" if mode == "groq" else "healthy"
        ):
            reason = statuses.get(m.name, "unknown") if m.enabled else "disabled"
        elif capability not in m.capabilities:
            reason = "capability"
        elif m.context < minimum:
            reason = "context"
        elif m.memory_mib > memory_mib:
            reason = "memory"
        else:
            reason = "eligible"
            eligible.append(m)
        decisions[m.name] = reason
    chosen = min(
        eligible,
        key=lambda m: (
            (m.latency_ms, m.cost_units, m.name)
            if policy == "latency"
            else (m.cost_units, m.latency_ms, m.name)
        ),
        default=None,
    )
    if chosen:
        decisions[chosen.name] = "selected"
    return chosen, decisions
