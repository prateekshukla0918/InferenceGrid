from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated, cast

from fastapi import Depends, Request
from inferencegrid.authentication import Authentication
from inferencegrid.config import Settings
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .throttle import Throttle


@dataclass
class Resources:
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    auth: Authentication
    throttle: Throttle


def resources(request: Request) -> Resources:
    return cast(Resources, request.app.state.resources)


Services = Annotated[Resources, Depends(resources)]


async def session(services: Services) -> AsyncIterator[AsyncSession]:
    async with services.sessions.begin() as transaction:
        yield transaction


# Finish commit (or rollback) before the response is sent, including on constraint failures.
Database = Annotated[AsyncSession, Depends(session, scope="function")]
