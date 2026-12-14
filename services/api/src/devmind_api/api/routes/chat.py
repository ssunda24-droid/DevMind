"""Chat endpoint: takes the conversation so far and streams back the AI's reply.

The reply is sent as one JSON object per line:
    {"type": "text", "text": "Hel"}      a piece of the answer (many of these)
    {"type": "done"}                     the answer is complete
    {"type": "error", "message": "..."}  something broke partway through
"""

import json
import logging
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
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


def explain(error: LLMError) -> tuple[int, str]:
    """Log the technical reason; return a status code and a message for the user."""
    logger.error("Chat failed: %s", error)
    if isinstance(error, LLMRateLimitError):
        return 429, "The AI has reached its usage limit. Please try again later."
    if isinstance(error, LLMInputTooLongError):
        return 413, "This conversation is too long. Please start a new chat."
    return 502, "The AI could not answer right now. Please try again."


def to_line(**event: str) -> str:
    return json.dumps(event) + "\n"


async def stream_events(first: str, rest: AsyncIterator[str]) -> AsyncIterator[str]:
    try:
        yield to_line(type="text", text=first)
        async for text in rest:
            yield to_line(type="text", text=text)
        yield to_line(type="done")
    except LLMError as error:
        _, message = explain(error)
        yield to_line(type="error", message=message)


@router.post("/chat")
async def chat(
    request: ChatRequest,
    provider: Annotated[LLMProvider, Depends(get_llm_provider)],
) -> StreamingResponse:
    pieces = provider.stream_reply(SYSTEM_PROMPT, request.messages)
    # Wait for the first piece before answering. Most failures (bad key, limit
    # reached) happen here, while we can still send a proper error status.
    try:
        first = await anext(pieces)
    except LLMError as error:
        status, message = explain(error)
        raise HTTPException(status, message) from error
    return StreamingResponse(
        stream_events(first, pieces), media_type="application/x-ndjson"
    )
