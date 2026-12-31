"""Private control-plane contracts. Only references cross the broker."""

from typing import Literal
from uuid import UUID

from pydantic import Field

from inferencegrid.agents.catalog import Contract, Definition, Skill
from inferencegrid.agents.context import deny
from inferencegrid.agents.delegation import approved_files
from inferencegrid.protocols.agents import Output, Task

from .streams import Dispatch


class Registration(Contract):
    instance_id: UUID
    name: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    pool: str = Field(max_length=80)
    capacity: int = Field(strict=True, ge=1, le=4)
    capabilities: tuple[Skill, ...] = Field(min_length=1, max_length=5)
    protocol: Literal["1.0"] = "1.0"


class Session(Contract):
    worker_id: UUID
    token: str = Field(repr=False)


class Fence(Contract):
    attempt_id: UUID
    generation: int = Field(strict=True, ge=1)


class Heartbeat(Contract):
    active: tuple[Fence, ...] = Field(default=(), max_length=4)
    mode: Literal["active", "drain", "offline"] = "active"


class Renewed(Contract):
    authorized: tuple[UUID, ...]


class Claim(Contract):
    message: Dispatch
    stream_id: str = Field(pattern=r"^[0-9]{1,20}-[0-9]{1,20}$")
    reclaimed: bool = False


class Work(Contract):
    inference: bool = False
    workflow_id: UUID
    fence: Fence
    agent: Definition
    task: Task
    values: dict[UUID, Output]

    async def read(self, key: UUID) -> Output:
        if key not in self.values:
            raise deny()
        return self.values[key]

    async def files(self) -> dict[str, bytes]:
        return await approved_files(self.agent, self.task)


class Decision(Contract):
    action: Literal["ack", "defer", "execute"]
    work: Work | None = None


class Completion(Contract):
    fence: Fence
    output: Output | None
    failure: Literal["NETWORK_FAILURE"] | None = None
