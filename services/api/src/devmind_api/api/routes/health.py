"""Health check endpoint: tells callers the API process is running."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from devmind_api.core.config import Environment, Settings, get_settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    environment: Environment


@router.get("/health")
def health_check(
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthResponse:
    # Liveness only: this must not depend on databases or other services,
    # so it stays fast and reliable even when they are down.
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
    )
