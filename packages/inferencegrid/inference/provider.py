import asyncio
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictInt

from inferencegrid.agents.catalog import Contract

from .catalog import Capability, Model

MAX_OUTPUT = 96
GROQ_OUTPUT = 768
OPTIONS = {"temperature": 0, "seed": 7, "num_predict": MAX_OUTPUT}


class Suggestion(Contract):
    value: str = Field(min_length=1, max_length=180, pattern=r"^[^\x00-\x1f]+$")


class InferenceRequest(Contract):
    capability: Literal["fixture.echo"] | Capability
    text: str = Field(min_length=1, max_length=4096)
    timeout_seconds: float = Field(default=1, gt=0, le=30)


class InferenceResponse(Contract):
    provider: str
    mode: Literal["deterministic-test", "ollama", "groq"]
    input_tokens: StrictInt | None = Field(default=None, ge=0)
    output_tokens: StrictInt | None = Field(default=None, ge=0)
    text: str = Field(max_length=4096)


class ProviderError(Exception):
    """Stable reason code only. Never expose a provider exception or input."""


class Provider(Protocol):
    capabilities: frozenset[str]

    async def generate(self, request: InferenceRequest) -> InferenceResponse: ...


class FixtureAdapter:
    capabilities = frozenset({"fixture.echo", "extract", "recommend"})

    async def generate(self, request: InferenceRequest) -> InferenceResponse:
        if request.capability == "fixture.echo":
            return InferenceResponse(
                provider="fixture", mode="deterministic-test", text=request.text
            )
        value = "Benchmark the service under load."
        if request.capability == "extract":
            value = "ledger-reader" if "component =" in request.text else "17"
        return InferenceResponse(
            provider="fixture",
            mode="deterministic-test",
            text=Suggestion(value=value).model_dump_json(),
            input_tokens=len(request.text.encode()) // 4,
            output_tokens=12,
        )


class Generated(BaseModel):
    model_config = ConfigDict(strict=True)
    model: str
    done: bool
    done_reason: str
    response: str
    prompt_eval_count: int | None = Field(default=None, ge=0)
    eval_count: int | None = Field(default=None, ge=0)


class OllamaAdapter:
    capabilities = frozenset({"extract", "recommend"})

    def __init__(self, model: Model, client: httpx.AsyncClient):
        self.model = model
        self.client = client

    async def generate(self, request: InferenceRequest) -> InferenceResponse:
        response = await self.client.post(
            "/api/generate",
            json={
                "model": self.model.name,
                "stream": False,
                "raw": True,
                "prompt": request.text,
                "format": Suggestion.model_json_schema(),
                "options": {**OPTIONS, "num_ctx": self.model.context},
            },
            timeout=request.timeout_seconds,
        )
        if response.status_code in (408, 429, 500, 502, 503, 504):
            raise ProviderError("PROVIDER_UNAVAILABLE")
        data = Generated.model_validate_json(response.raise_for_status().content)
        if data.model != self.model.name or not data.done or data.done_reason != "stop":
            raise ProviderError("INVALID_RESPONSE")
        return InferenceResponse(
            provider=self.model.name,
            mode="ollama",
            text=data.response,
            input_tokens=data.prompt_eval_count,
            output_tokens=data.eval_count,
        )


async def infer(provider: Provider, request: InferenceRequest) -> InferenceResponse:
    if request.capability not in provider.capabilities:
        raise ProviderError("UNSUPPORTED_CAPABILITY")
    try:
        async with asyncio.timeout(request.timeout_seconds):
            return InferenceResponse.model_validate(await provider.generate(request))
    except ProviderError:
        raise
    except (TimeoutError, httpx.TimeoutException):
        raise ProviderError("PROVIDER_TIMEOUT") from None
    except httpx.TransportError:
        raise ProviderError("PROVIDER_UNAVAILABLE") from None
    except Exception:
        raise ProviderError("PROVIDER_FAILURE") from None


class GroqAdapter:
    capabilities = frozenset({"extract", "recommend"})
    model = "openai/gpt-oss-20b"

    def __init__(self, key: SecretStr, client: httpx.AsyncClient):
        self.key, self.client = key, client

    async def generate(self, request: InferenceRequest) -> InferenceResponse:
        instruction = request.text.removeprefix("<|im_start|>user\n").removesuffix(
            "<|im_end|>\n<|im_start|>assistant\n"
        )
        if len(instruction.encode()) > 1024:
            raise ProviderError("INPUT_LIMIT")
        response = await self.client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": "Bearer " + self.key.get_secret_value()},
            json={
                "model": self.model,
                "messages": [{"role": "user", "content": instruction}],
                "reasoning_effort": "low",
                "temperature": 0,
                "max_completion_tokens": GROQ_OUTPUT,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "suggestion",
                        "strict": True,
                        "schema": {
                            "type": "object",
                            "properties": {"value": {"type": "string"}},
                            "required": ["value"],
                            "additionalProperties": False,
                        },
                    },
                },
            },
            timeout=request.timeout_seconds,
        )
        if response.status_code in (402, 429):
            raise ProviderError("PROVIDER_QUOTA")
        data = response.raise_for_status().json()
        choice = data["choices"][0]
        if data["model"] != self.model or choice["finish_reason"] != "stop":
            raise ProviderError("INVALID_RESPONSE")
        return InferenceResponse(
            provider=self.model,
            mode="groq",
            text=choice["message"]["content"],
            input_tokens=data["usage"]["prompt_tokens"],
            output_tokens=data["usage"]["completion_tokens"],
        )
