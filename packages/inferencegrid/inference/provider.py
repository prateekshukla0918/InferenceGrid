import asyncio
from typing import Literal, Protocol

from pydantic import Field

from inferencegrid.agents.catalog import Contract


class InferenceRequest(Contract):
    capability: Literal["fixture.echo"]
    text: str = Field(min_length=1, max_length=4096)
    timeout_seconds: float = Field(default=1, gt=0, le=30)


class InferenceResponse(Contract):
    provider: str
    mode: Literal["deterministic-test"]
    text: str = Field(max_length=4096)


class ProviderError(Exception):
    """Stable reason code only. Never expose a provider exception or input."""


class Provider(Protocol):
    capabilities: frozenset[str]

    async def generate(self, request: InferenceRequest) -> InferenceResponse: ...


class FixtureAdapter:
    capabilities = frozenset({"fixture.echo"})

    async def generate(self, request: InferenceRequest) -> InferenceResponse:
        return InferenceResponse(provider="fixture", mode="deterministic-test", text=request.text)


async def infer(provider: Provider, request: InferenceRequest) -> InferenceResponse:
    if request.capability not in provider.capabilities:
        raise ProviderError("UNSUPPORTED_CAPABILITY")
    try:
        async with asyncio.timeout(request.timeout_seconds):
            return InferenceResponse.model_validate(await provider.generate(request))
    except TimeoutError:
        raise ProviderError("PROVIDER_TIMEOUT") from None
    except Exception:
        raise ProviderError("PROVIDER_FAILURE") from None
