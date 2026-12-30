import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import TextIO
from uuid import UUID

correlation_id: ContextVar[UUID] = ContextVar("correlation_id")
logger = logging.getLogger("inferencegrid.http")


def configure(level: str, *, stream: TextIO | None = None) -> None:
    logger.setLevel(level)
    logger.propagate = False
    logger.handlers = [logging.StreamHandler(stream if stream is not None else sys.stdout)]
    # The server's default access records include untrusted raw paths and query parameters.
    logging.getLogger("uvicorn.access").disabled = True


def log_request(method: str, route: str, status: int, duration_ms: float) -> None:
    level = logging.ERROR if status >= 500 else logging.WARNING if status >= 400 else logging.INFO
    logger.log(
        level,
        json.dumps(
            {
                "timestamp": datetime.now(UTC).isoformat(),
                "severity": logging.getLevelName(level),
                "service": "inferencegrid.api",
                "correlation_id": str(correlation_id.get()),
                "method": method,
                "route": route,
                "status": status,
                "duration_ms": round(duration_ms, 3),
            }
        ),
    )


def log_interaction(
    *,
    workflow_id: UUID,
    agent_id: UUID,
    message_id: UUID | None,
    correlation: UUID,
    kind: str,
    depth: int,
    version: int,
    duration_ms: float,
    outcome: str,
    reason: str | None = None,
) -> None:
    """Only engine-owned identifiers and reason codes belong here, never agent text."""
    logger.info(
        json.dumps(
            {
                "timestamp": datetime.now(UTC).isoformat(),
                "service": "inferencegrid.agents",
                "severity": "INFO",
                "workflow_id": str(workflow_id),
                "agent_id": str(agent_id),
                "message_id": str(message_id) if message_id else None,
                "correlation_id": str(correlation),
                "event_type": kind,
                "depth": depth,
                "context_revision": version,
                "duration_ms": round(duration_ms, 3),
                "outcome": outcome,
                "failure_code": reason,
            }
        )
    )
