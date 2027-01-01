"""Inference mutations always run under the owning workflow's row lock."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from inferencegrid.persistence.models import InferenceCall, Workflow

from .provider import GROQ_OUTPUT, MAX_OUTPUT, InferenceResponse


def admit(row: Workflow, call: InferenceCall, amount: int) -> bool:
    if row.tokens_used + row.tokens_reserved + amount > row.limits["token_budget"]:
        return False
    row.tokens_reserved += amount
    row.revision += 1
    call.reserved = amount
    call.state = "RESERVED"
    return True


def reconcile(
    row: Workflow,
    call: InferenceCall,
    now: datetime,
    response: InferenceResponse | None,
    error: str | None,
    *,
    revoked: bool = False,
) -> None:
    if call.state != "RESERVED":
        return
    # An ambiguous timeout, a dead worker or missing provider counters must
    # never release allowance that might already have been spent.
    charged = call.reserved
    call.usage = "conservative"
    if response:
        prompt = response.input_tokens
        generated = response.output_tokens
        if prompt is not None and generated is not None:
            if prompt + generated > call.reserved or generated > (
                GROQ_OUTPUT if call.mode == "groq" else MAX_OUTPUT
            ):
                error = "USAGE_OVERRUN"
            else:
                call.input_tokens = prompt
                call.output_tokens = generated
                charged = prompt + generated
                call.usage = "simulated" if call.mode == "test" else "reported"
    row.tokens_reserved -= call.reserved
    row.revision += 1
    row.tokens_used += charged
    call.charged = charged
    call.finished_at = now
    call.error_code = error
    call.state = "REVOKED" if revoked else "FAILED" if error else "SUCCEEDED"


async def revoke(db: AsyncSession, row: Workflow, attempt: UUID, now: datetime, error: str) -> None:
    if row.tokens_reserved:
        call = await db.scalar(
            select(InferenceCall)
            .where(InferenceCall.attempt_id == attempt, InferenceCall.state == "RESERVED")
            .with_for_update()
        )
        if call:
            reconcile(row, call, now, None, error, revoked=True)
            call.latency_ms = max(0, int((now - call.created_at).total_seconds() * 1000))
