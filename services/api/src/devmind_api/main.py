"""Application entry point: builds the FastAPI app from its parts."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from devmind_api.api.routes import chat, conversations, health
from devmind_api.core.config import Settings, get_settings
from devmind_api.db import models  # noqa: F401  (registers the tables)
from devmind_api.db.database import create_tables


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app. Pass `settings` to override configuration (used by tests)."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Runs once when the server starts...
        engine = create_async_engine(settings.database_url)
        await create_tables(engine)
        app.state.sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
        yield
        # ...and once when it stops.
        await engine.dispose()

    app = FastAPI(title="DevMind API", version=settings.app_version, lifespan=lifespan)

    # Make every route that asks for settings (via Depends) get these ones.
    app.dependency_overrides[get_settings] = lambda: settings

    # Let the trusted websites in settings.cors_origins call this API from a browser.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health.router)
    app.include_router(chat.router)
    app.include_router(conversations.router)
    return app


app = create_app()
