from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from inferencegrid.authentication import Authentication
from inferencegrid.config import Settings
from inferencegrid.observability.logging import configure
from inferencegrid.persistence.database import make_engine
from sqlalchemy.ext.asyncio import async_sessionmaker

from . import agents, auth, collaboration, health, workflows
from .dependencies import Resources
from .http import ErrorEnvelope, RequestBoundary, register_errors
from .throttle import Throttle


def create_app(settings: Settings) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure(settings.log_level)
        engine = make_engine(settings)
        app.state.resources = Resources(
            settings,
            async_sessionmaker(engine, expire_on_commit=False),
            Authentication(settings),
            Throttle(),
        )
        try:
            yield
        finally:
            await engine.dispose()

    app = FastAPI(
        title="InferenceGrid",
        version="0.1.0",
        lifespan=lifespan,
        redirect_slashes=False,
        responses={
            422: {"model": ErrorEnvelope},
            "default": {"model": ErrorEnvelope, "description": "Request error"},
        },
    )
    app.add_middleware(RequestBoundary)
    register_errors(app)
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(agents.router, prefix="/api/v1")
    app.include_router(collaboration.router, prefix="/api/v1")
    app.include_router(workflows.router, prefix="/api/v1")
    return app
