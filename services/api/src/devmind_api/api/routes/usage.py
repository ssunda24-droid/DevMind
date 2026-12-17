"""How many chat messages the signed-in person has left today."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from devmind_api.core.auth import CurrentUserDep
from devmind_api.core.config import Settings, get_settings
from devmind_api.db.database import SessionDep
from devmind_api.db.usage import messages_used_today

router = APIRouter(tags=["usage"])


class UsageResponse(BaseModel):
    used: int
    limit: int


@router.get("/usage")
async def get_usage(
    session: SessionDep,
    user: CurrentUserDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> UsageResponse:
    return UsageResponse(
        used=await messages_used_today(session, user.id),
        limit=settings.daily_message_limit,
    )
