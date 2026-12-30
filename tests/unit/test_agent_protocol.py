import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from inferencegrid.agents.catalog import Needs, Skill
from inferencegrid.agents.context import Bounds
from inferencegrid.inference.provider import (
    FixtureAdapter,
    InferenceRequest,
    InferenceResponse,
    ProviderError,
    infer,
)
from inferencegrid.protocols.agents import Envelope, canonical, decode
from pydantic import ValidationError


def test_wire_roundtrip_and_rejection() -> None:
    now = datetime.now(UTC)
    envelope = Envelope(
        workflow_id=uuid4(),
        task_id=uuid4(),
        sender_agent_id=uuid4(),
        recipient_agent_id=uuid4(),
        message_type="capability.discover",
        created_at=now,
        deadline=now + timedelta(seconds=10),
        correlation_id=uuid4(),
        causation_id=None,
        payload=Needs(required=(Skill.PLAN,)),
    )
    wire = canonical(envelope)
    assert decode(wire) == envelope
    for malformed in (
        b"{" + b'"task_id":null,' + wire[1:],
        wire.replace(b'"protocol_version":"1.0",', b""),
        b" " * 65536 + wire,
        wire.replace(b'"required":', b'"unknown":[[[[[[[[]]]]]]]],"required":'),
    ):
        with pytest.raises(ValueError):
            decode(malformed)
    for error in (
        {"protocol_version": "2.0"},
        {"payload": {"function": "untrusted"}},
        {"message_type": "agent.result"},
        {"deadline": now},
        {"created_at": "no timestamp"},
        {"causation_id": envelope.message_id},
        {"extra": True},
        {"task_id": None},
    ):
        with pytest.raises(ValidationError):
            Envelope.model_validate({**envelope.model_dump(), **error})
    for limits in ({"max_depth": 4}, {"max_tasks": 17}, {"seconds": 601}, {"max_messages": 65}):
        with pytest.raises(ValidationError):
            Bounds.model_validate(limits)


async def test_provider_is_explicit_and_bounded() -> None:
    request = InferenceRequest(capability="fixture.echo", text="fixture", timeout_seconds=0.01)
    result = await infer(FixtureAdapter(), request)
    assert result.mode == "deterministic-test" and result.text == "fixture"

    class Slow(FixtureAdapter):
        async def generate(self, request: InferenceRequest) -> InferenceResponse:
            await asyncio.sleep(1)
            raise AssertionError

    with pytest.raises(ProviderError, match="PROVIDER_TIMEOUT"):
        await infer(Slow(), request)

    class Broken(FixtureAdapter):
        async def generate(self, request: InferenceRequest) -> InferenceResponse:
            raise RuntimeError(request.text)

    with pytest.raises(ProviderError, match=r"^PROVIDER_FAILURE$"):
        await infer(Broken(), request)
    adapter = FixtureAdapter()
    adapter.capabilities = frozenset()
    with pytest.raises(ProviderError, match="UNSUPPORTED_CAPABILITY"):
        await infer(adapter, request)
