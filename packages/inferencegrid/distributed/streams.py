"""Reference-only envelopes. Stream ownership is independent of execution authority."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal, Self, cast
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator
from redis.asyncio import Redis
from redis.exceptions import ResponseError

from inferencegrid.agents.catalog import Contract, Skill
from inferencegrid.config import ClusterSettings

type Entry = tuple[bytes, dict[bytes, bytes]]
GROUP = "agents-v1"


class Dispatch(Contract):
    dispatch_id: UUID
    workflow_id: UUID
    task_id: UUID
    generation: int = Field(strict=True, ge=1)
    correlation_id: UUID
    protocol: Literal["1.0"]
    created_at: AwareDatetime
    deadline: AwareDatetime
    required: tuple[Skill, ...] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def valid(self) -> Self:
        if (
            self.created_at.utcoffset() != timedelta(0)
            or self.deadline.utcoffset() != timedelta(0)
            or self.created_at >= self.deadline
            or len(set(self.required)) != len(self.required)
        ):
            raise ValueError("Invalid dispatch")
        return self


@dataclass(frozen=True)
class Delivery:
    stream_id: str
    dispatch: Dispatch | None
    reclaimed: bool = False


class Streams:
    def __init__(self, config: ClusterSettings):
        self.client = Redis.from_url(
            config.broker(),
            socket_connect_timeout=1,
            socket_timeout=2,
            decode_responses=False,
            protocol=2,
        )
        self.key = config.pool + ":dispatch"
        self.cursor = b"0-0"

    async def close(self) -> None:
        await self.client.aclose()

    async def ensure(self) -> None:
        try:
            await self.client.xgroup_create(self.key, GROUP, id="0-0", mkstream=True)
        except ResponseError as exc:
            if not str(exc).startswith("BUSYGROUP"):
                raise

    async def publish(self, message: Dispatch) -> str:
        identifier = await self.client.xadd(self.key, {"dispatch": message.model_dump_json()})
        return identifier if isinstance(identifier, str) else identifier.decode("ascii")

    def delivery(self, key: bytes, fields: dict[bytes, bytes], reclaimed: bool = False) -> Delivery:
        raw = fields.get(b"dispatch", b"")
        dispatch = None
        if len(fields) == 1 and len(raw) <= 2048:
            try:
                dispatch = Dispatch.model_validate_json(raw, strict=True)
            except ValueError:
                pass
        return Delivery(key.decode("ascii"), dispatch, reclaimed)

    async def read(self, consumer: str, block: int = 200) -> Delivery | None:
        response = await self.client.xreadgroup(
            GROUP, consumer, {self.key: ">"}, count=1, block=block
        )
        streams = cast(list[tuple[bytes, list[Entry]]], response)
        return self.delivery(*streams[0][1][0]) if streams else None

    async def reclaim(self, consumer: str, idle_ms: int) -> Delivery | None:
        data = await self.client.xautoclaim(
            self.key, GROUP, consumer, idle_ms, self.cursor, count=1
        )
        self.cursor = data[0]
        entries = cast(list[Entry], data[1])
        return self.delivery(*entries[0], reclaimed=True) if entries else None

    async def acknowledge(self, identifier: str) -> None:
        # This deployment has one group. Delete only the specific settled entry.
        async with self.client.pipeline(transaction=True) as pipe:
            pipe.xack(self.key, GROUP, identifier)
            pipe.xdel(self.key, identifier)
            await pipe.execute()

    async def health(self) -> dict[str, int]:
        pending = await self.client.xpending(self.key, GROUP)
        length = await self.client.xlen(self.key)
        size = int(pending["pending"])
        return {"backlog": max(0, int(length) - size), "pending": size}
