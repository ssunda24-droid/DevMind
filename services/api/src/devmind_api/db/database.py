"""Database connection and sessions.

A "session" is one conversation with the database: we read and write through it,
then commit (save) or roll back (undo) everything together.
"""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any, ClassVar

from fastapi import Depends, Request
from sqlalchemy import DateTime
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Parent class for every table."""

    # Times are saved with their time zone (TIMESTAMPTZ in PostgreSQL). Our
    # times are UTC-aware; PostgreSQL refuses them in columns without a zone.
    type_annotation_map: ClassVar[dict[Any, Any]] = {datetime: DateTime(timezone=True)}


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
