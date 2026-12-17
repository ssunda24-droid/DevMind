"""Application entry point: builds the FastAPI app from its parts."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from devmind_api.api.routes import chat, conversations, health, usage
from devmind_api.core.config import Settings, get_settings
from devmind_api.db.migrate import run_migrations
from devmind_api.integrations.auth.firebase import FirebaseTokenVerifier


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app. Pass `settings` to override configuration (used by tests)."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Runs once when the server starts...
        if not settings.firebase_project_id:
            raise RuntimeError(
                "FIREBASE_PROJECT_ID is not set. Logins need it: see the README."
            )
        app.state.token_verifier = FirebaseTokenVerifier(settings.firebase_project_id)

        # Update the database tables to the latest version. Alembic runs its own
        # event loop, so it gets its own thread.
        await asyncio.to_thread(run_migrations, settings.database_url)
        engine = create_async_engine(settings.database_url)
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
    app.include_router(usage.router)
    return app


app = create_app()
