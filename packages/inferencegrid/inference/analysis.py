"""Only vetted fixture lines are visible to the model. Citations stay host-owned."""

import hashlib
import json
import re
from uuid import UUID

from inferencegrid.agents.evidence import analyze, observation
from inferencegrid.protocols.agents import Analysis, AnalysisInput, Finding

from .catalog import Model
from .provider import OPTIONS, InferenceRequest, Suggestion

DEFAULT_CLAIM = "The fixture establishes a performance guarantee."


def render(body: AnalysisInput, files: dict[str, bytes], timeout: float) -> InferenceRequest:
    topic = body.topic
    if topic in ("architecture", "dependencies"):
        component = topic == "architecture"
        path = "service.ini" if component else "dependencies.txt"
        lines = [line for line in files[path].decode().splitlines() if observation(path, line)]
        field = "component" if component else "PostgreSQL version number (digits only)"
        instruction = f"Extract the {field} from {' '.join(lines)}. JSON only with key value."
    else:
        instruction = (
            "Suggest one short measurement to test the following unverified performance hypothesis. "
            "Do not assert results. Return a single sentence under 120 characters in JSON field value. Hypothesis: "
            + json.dumps(body.claim).replace("<", "\\u003c").replace(">", "\\u003e")
        )
    return InferenceRequest(
        capability="extract" if topic in ("architecture", "dependencies") else "recommend",
        text="<|im_start|>user\n" + instruction + "<|im_end|>\n<|im_start|>assistant\n",
        timeout_seconds=timeout,
    )


def validate(body: AnalysisInput, raw: str) -> Suggestion:
    answer = Suggestion.model_validate_json(raw, strict=True)
    pattern = {"architecture": r"[a-z-]{1,48}", "dependencies": r"[0-9]{1,3}"}.get(
        body.topic or "", r".*\S.*"
    )
    if not re.fullmatch(pattern, answer.value):
        raise ValueError("Invalid model value")
    return answer


def cache_key(
    body: AnalysisInput,
    model: Model,
    request: InferenceRequest,
    policy: str = "latency",
    ttl: int = 0,
) -> str:
    payload = dict(
        adapter="raw-v1",
        policy=policy,
        ttl=ttl,
        model=model.model_dump(),
        input=body.model_dump(),
        prompt=request.text,
        capability=request.capability,
        options=OPTIONS,
        schema=Suggestion.model_json_schema(),
    )
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def project(
    body: AnalysisInput, files: dict[str, bytes], workflow: UUID, answer: Suggestion | None
) -> Analysis:
    observations = analyze(files, workflow)
    if body.topic in ("architecture", "dependencies"):
        component = body.topic == "architecture"
        path = "service.ini" if component else "dependencies.txt"
        observations = [f for f in observations if f.evidence and f.evidence.path == path]
        if answer:
            label = "component" if component else "PostgreSQL version"
            # A mismatched extraction keeps the genuine line reference. The
            # independent verifier must reject the resulting claim.
            observations = [
                f.model_copy(update={"claim": f"Declared {label} is {answer.value}."})
                for f in observations
            ]
    else:
        if body.topic == "performance":
            observations = []
        observations.append(Finding(category="unverified", claim=body.claim))
        if answer:
            observations.append(Finding(category="inferred", claim=answer.value))
    return Analysis(findings=tuple(observations))


def fingerprint(output: Analysis) -> str:
    # Worker-generated finding IDs are fresh even for identical extractions.
    value = output.model_dump(mode="json", exclude={"findings": {"__all__": {"id"}}})
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
