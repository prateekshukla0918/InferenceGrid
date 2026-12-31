"""Closed retry allowlist for the built-in read-only DAG tasks."""

from datetime import datetime, timedelta
from random import uniform

from pydantic import BaseModel, ConfigDict, Field

TRANSIENT = frozenset(
    {
        "NETWORK_FAILURE",
        "PROVIDER_UNAVAILABLE",
        "INFERENCE_BUSY",
        "PROVIDER_TIMEOUT",
        "LEASE_EXPIRED",
        "LEASE_EXHAUSTED",
        "LOCAL_INTERRUPTION",
    }
)
TERMINATIONS = frozenset(
    {
        "OWNER_CANCELLED",
        "TOKEN_BUDGET",
        "USAGE_OVERRUN",
        "TASK_TIMEOUT",
        "DEADLINE_EXCEEDED",
    }
)


def classify(error: str) -> str:
    if error in TERMINATIONS:
        return "termination"
    return "transient" if error in TRANSIENT else "permanent"


class RetryPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    max_attempts: int = Field(default=3, ge=1, le=8, strict=True)
    max_delay_seconds: float = Field(default=30, gt=0, le=120)

    def schedule(
        self,
        error: str,
        ordinal: int,
        now: datetime,
        deadline: datetime,
        *,
        budget_exhausted: bool = False,
    ) -> tuple[datetime | None, str | None]:
        kind = classify(error)
        if kind != "transient":
            return None, kind.upper()
        if error == "LEASE_EXHAUSTED":
            return None, "REASSIGNMENT_LIMIT"
        if error == "PROVIDER_TIMEOUT":
            # The adapter already had its bounded same-mode fallback opportunity.
            # Avoid another task-level replay of an ambiguous provider outcome.
            return None, "UNCERTAIN_PROVIDER_OUTCOME"
        if ordinal >= self.max_attempts:
            return None, "ATTEMPT_LIMIT"
        if budget_exhausted:
            return None, "TOKEN_BUDGET"
        # Preserve the existing immediate lease handoff. All other failures
        # get one sampled delay, persisted alongside the failed attempt.
        delay = (
            0.0
            if error == "LEASE_EXPIRED"
            else uniform(0.8, 1.0) * min(2**ordinal, self.max_delay_seconds)
        )
        due = now + timedelta(seconds=delay)
        if due >= deadline:
            return None, "DEADLINE"
        return due, None
