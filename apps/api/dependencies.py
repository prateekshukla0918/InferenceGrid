from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Annotated, Protocol, cast
from uuid import UUID

from fastapi import Depends, Request
from inferencegrid.authentication import Authentication
from inferencegrid.config import Settings
from inferencegrid.inference.engine import Engine
from inferencegrid.orchestration.runner import Supervisor
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .throttle import Throttle


class Backend(Protocol):
    def launch(self, owner: UUID, workflow: UUID, *, cancel: bool = False) -> object: ...
    async def shutdown(self) -> None: ...


@dataclass
class Resources:
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    auth: Authentication
    throttle: Throttle
    supervisor: Backend
    inference: Engine
    streams: dict[UUID, int] = field(default_factory=dict)

    @property
    def pool(self) -> str | None:
        return self.settings.pool if self.settings.execution_backend == "distributed" else None


def resources(request: Request) -> Resources:
    return cast(Resources, request.app.state.resources)


Services = Annotated[Resources, Depends(resources)]


async def session(services: Services) -> AsyncIterator[AsyncSession]:
    async with services.sessions.begin() as transaction:
        yield transaction
        command = transaction.info.get("execution")
    # Launch or signal only after the request transaction has committed. A failed
    # commit must never wake a coordinator or revoke an existing task's slot.
    if command:
        owner, workflow, cancel = command
        if services.settings.execution_backend == "serverless":
            # Function-scoped dependency teardown completes before sending HTTP.
            assert isinstance(services.supervisor, Supervisor)
            await services.supervisor.launch(owner, workflow)
        else:
            services.supervisor.launch(owner, workflow, cancel=cancel)


# Finish commit (or rollback) before the response is sent, including on constraint failures.
Database = Annotated[AsyncSession, Depends(session, scope="function")]
