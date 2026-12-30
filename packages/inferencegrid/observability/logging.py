import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from uuid import UUID

correlation_id: ContextVar[UUID] = ContextVar("correlation_id")
logger = logging.getLogger("inferencegrid.http")


def configure(level: str) -> None:
    logger.setLevel(level)
    logger.propagate = False
    logger.handlers = [logging.StreamHandler(sys.stdout)]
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
