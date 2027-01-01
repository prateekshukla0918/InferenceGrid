from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from inferencegrid.config import Settings


def make_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        pool_size=1 if settings.execution_backend == "serverless" else 3,
        max_overflow=1,
        pool_timeout=3,
        hide_parameters=True,
        pool_recycle=120 if settings.execution_backend == "serverless" else -1,
        connect_args={
            "connect_timeout": 3,
            "options": "-c timezone=UTC -c statement_timeout=10000",
        },
    )
