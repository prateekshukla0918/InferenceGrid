from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from inferencegrid.authentication import Authentication
from inferencegrid.config import Settings
from inferencegrid.distributed.backend import DistributedBackend
from inferencegrid.inference.catalog import GROQ_MODEL
from inferencegrid.inference.engine import Engine
from inferencegrid.observability.logging import configure
from inferencegrid.orchestration.retry import RetryPolicy
from inferencegrid.orchestration.runner import Supervisor
from inferencegrid.persistence.database import make_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker

from . import (
    agents,
    auth,
    collaboration,
    dashboard,
    execution,
    health,
    recovery,
    workers,
    workflows,
)
from . import inference as inference_api
from .dependencies import Resources
from .http import ErrorEnvelope, RequestBoundary, register_errors
from .throttle import Throttle


def create_app(settings: Settings) -> FastAPI:
    hosted = settings.execution_backend == "serverless"
    if hosted:
        settings = settings.model_copy(
            update=dict(
                models=(GROQ_MODEL,),
                retry=RetryPolicy(max_attempts=1),
                local_slots=1,
                inference_cache_seconds=0,
            )
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure(settings.log_level)
        engine = make_engine(settings)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        inference = Engine(settings, sessions)
        supervisor = (
            DistributedBackend(sessions, settings)
            if settings.execution_backend == "distributed"
            else Supervisor(sessions, settings.local_slots, inference=inference)
        )
        if not hosted and isinstance(supervisor, Supervisor):
            try:
                await supervisor.recover()
            except (SQLAlchemyError, OSError):
                supervisor.request_recovery()
        app.state.resources = Resources(
            settings,
            sessions,
            Authentication(settings),
            Throttle(),
            supervisor,
            inference,
        )
        try:
            yield
        finally:
            await supervisor.shutdown()
            await inference.http.aclose()
            await engine.dispose()

    app = FastAPI(
        title="InferenceGrid",
        openapi_url=None if settings.env == "production" else "/openapi.json",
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
    app.include_router(inference_api.router, prefix="/api/v1")
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(agents.router, prefix="/api/v1")
    if hosted:
        app.include_router(execution.hosted, prefix="/api/v1")
    app.include_router(collaboration.router, prefix="/api/v1")
    app.include_router(execution.router, prefix="/api/v1")
    app.include_router(dashboard.router, prefix="/api/v1")
    app.include_router(recovery.router, prefix="/api/v1")
    app.include_router(workflows.router, prefix="/api/v1")
    if settings.execution_backend == "distributed":
        app.include_router(workers.internal, prefix="/api/v1")
        app.include_router(workers.router, prefix="/api/v1")
    return app
