import certifi
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from inferencegrid.config import Settings


def make_engine(settings: Settings) -> AsyncEngine:
    url = make_url(settings.database_url.get_secret_value())
    if settings.execution_backend == "serverless" and url.query.get("sslrootcert") == "system":
        # Bundled libpq can lack a default CA path on macOS and serverless Linux.
        url = url.update_query_dict({"sslrootcert": certifi.where()})
    return create_async_engine(
        url,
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
