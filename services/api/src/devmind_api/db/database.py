"""Database connection and sessions.

A "session" is one conversation with the database: we read and write through it,
then commit (save) or roll back (undo) everything together.
"""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Parent class for every table."""


async def create_tables(engine: AsyncEngine) -> None:
    # Creates tables that don't exist yet; never changes or deletes existing ones.
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


SessionMaker = async_sessionmaker[AsyncSession]


def get_sessionmaker(request: Request) -> SessionMaker:
    """The session factory that create_app() stored when the app started."""
    return request.app.state.sessionmaker


async def get_session(
    sessionmaker: Annotated[SessionMaker, Depends(get_sessionmaker)],
) -> AsyncIterator[AsyncSession]:
    """Give a route a session, and close it when the request is finished."""
    async with sessionmaker() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SessionMakerDep = Annotated[SessionMaker, Depends(get_sessionmaker)]
