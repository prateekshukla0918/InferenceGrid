import asyncio

from fastapi import APIRouter
from inferencegrid.distributed.backend import DistributedBackend
from inferencegrid.errors import ServiceError
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .dependencies import Services

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "live"}


@router.get("/health/ready")
async def ready(services: Services) -> dict[str, str]:
    try:
        async with asyncio.timeout(services.settings.readiness_seconds):
            async with services.sessions() as session:
                revision = await session.scalar(text("SELECT version_num FROM alembic_version"))
                if revision != "0005":
                    raise ServiceError(503, "SCHEMA_UNAVAILABLE", "Schema not ready.")
    except (TimeoutError, SQLAlchemyError, OSError):
        raise ServiceError(503, "DATABASE_UNAVAILABLE", "Database unavailable.") from None
    if isinstance(services.supervisor, DistributedBackend):
        try:
            async with asyncio.timeout(services.settings.readiness_seconds):
                await services.supervisor.stream.client.ping()
        except (TimeoutError, RedisError, OSError):
            raise ServiceError(503, "BROKER_UNAVAILABLE", "Broker unavailable.") from None
    return {"status": "ready"}
