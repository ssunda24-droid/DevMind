"""Chat endpoint: takes the conversation so far and returns the AI's reply."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from devmind_api.integrations.llm.base import (
    ChatMessage,
    LLMError,
    LLMInputTooLongError,
    LLMProvider,
    LLMRateLimitError,
)
from devmind_api.integrations.llm.factory import get_llm_provider

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])

SYSTEM_PROMPT = (
    "You are DevMind, a friendly assistant for software developers. "
    "Answer clearly and briefly, in plain text without Markdown formatting."
)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)


class ChatResponse(BaseModel):
    reply: str


@router.post("/chat")
async def chat(
    request: ChatRequest,
    provider: Annotated[LLMProvider, Depends(get_llm_provider)],
) -> ChatResponse:
    # Users get a simple message; the technical reason only goes to our logs.
    try:
        reply = await provider.reply(SYSTEM_PROMPT, request.messages)
    except LLMRateLimitError as error:
        logger.warning("Chat failed: %s", error)
        raise HTTPException(
            429, "The AI has reached its usage limit. Please try again later."
        ) from error
    except LLMInputTooLongError as error:
        logger.warning("Chat failed: %s", error)
        raise HTTPException(
            413, "This conversation is too long. Please start a new chat."
        ) from error
    except LLMError as error:
        logger.error("Chat failed: %s", error)
        raise HTTPException(
            502, "The AI could not answer right now. Please try again."
        ) from error
    return ChatResponse(reply=reply)
