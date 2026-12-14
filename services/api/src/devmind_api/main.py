"""Application entry point: builds the FastAPI app from its parts."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from devmind_api.api.routes import chat, health
from devmind_api.core.config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app. Pass `settings` to override configuration (used by tests)."""
    settings = settings or get_settings()
    app = FastAPI(title="DevMind API", version=settings.app_version)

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
    return app


app = create_app()
