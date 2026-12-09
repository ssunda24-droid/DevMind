"""Application entry point: builds the FastAPI app from its parts."""

from fastapi import FastAPI

from devmind_api.api.routes import health
from devmind_api.core.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="DevMind API", version=settings.app_version)
    app.include_router(health.router)
    return app


app = create_app()
