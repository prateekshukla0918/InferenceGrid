from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated, cast

from fastapi import Depends, Request
from inferencegrid.authentication import Authentication
from inferencegrid.config import Settings
from inferencegrid.orchestration.runner import Supervisor
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .throttle import Throttle


@dataclass
class Resources:
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    auth: Authentication
    throttle: Throttle
    supervisor: Supervisor


def resources(request: Request) -> Resources:
    return cast(Resources, request.app.state.resources)


Services = Annotated[Resources, Depends(resources)]


async def session(services: Services) -> AsyncIterator[AsyncSession]:
    async with services.sessions.begin() as transaction:
        yield transaction
        command = transaction.info.get("local_execution")
    # Launch or signal only after the request transaction has committed. A failed
    # commit must never wake a coordinator or revoke an existing task's slot.
    if command:
        owner, workflow, cancel = command
        services.supervisor.launch(owner, workflow, cancel=cancel)


# Finish commit (or rollback) before the response is sent, including on constraint failures.
Database = Annotated[AsyncSession, Depends(session, scope="function")]
