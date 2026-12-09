"""Health check endpoint: tells callers the API process is running."""

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str


@router.get("/health")
def health_check() -> HealthResponse:
    # Liveness only: this must not depend on databases or other services,
    # so it stays fast and reliable even when they are down.
    return HealthResponse(status="ok", service="devmind-api", version="0.1.0")
