"""Chat endpoint: adds a message to a conversation and streams back the AI's reply.

The reply is sent as one JSON object per line:
    {"type": "text", "text": "Hel"}             a piece of the answer (many)
    {"type": "done", "conversation_id": 7}      complete, and saved
    {"type": "error", "message": "..."}         something broke partway through

The question and the answer are saved together, only once the answer is
complete. If anything fails, nothing is saved.
"""

import json
import logging
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from devmind_api.core.auth import CurrentUserDep
from devmind_api.core.config import Settings, get_settings
from devmind_api.db.database import SessionMaker, SessionMakerDep
from devmind_api.db.models import Conversation, Message, utc_now
from devmind_api.db.usage import use_one_message
from devmind_api.integrations.auth.base import CurrentUser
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

# How many earlier messages the AI sees. Even, so it starts with a user message.
MAX_HISTORY = 10


class ChatRequest(BaseModel):
    conversation_id: int | None = None  # None starts a new conversation
    content: str = Field(min_length=1, max_length=4000)


def explain(error: LLMError) -> tuple[int, str]:
    """Log the technical reason; return a status code and a message for the user."""
    logger.error("Chat failed: %s", error)
    if isinstance(error, LLMRateLimitError):
        return 429, "The AI has reached its usage limit. Please try again later."
    if isinstance(error, LLMInputTooLongError):
        return 413, "This conversation is too long. Please start a new chat."
    return 502, "The AI could not answer right now. Please try again."


def make_title(text: str) -> str:
    """First line-ish of the first message, short enough for the chat list."""
    title = " ".join(text.split())
    return title if len(title) <= 60 else title[:57].rstrip() + "…"


def to_line(**event: object) -> str:
    return json.dumps(event) + "\n"


async def load_history(
    sessionmaker: SessionMaker, conversation_id: int, user: CurrentUser
) -> list[ChatMessage]:
    async with sessionmaker() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None or conversation.owner_id != user.id:
            raise HTTPException(404, "Conversation not found")
        newest_first = await session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.id.desc())
            .limit(MAX_HISTORY)
        )
        return [
            ChatMessage(role=m.role, content=m.content)
            for m in reversed(newest_first.all())
        ]


async def save_exchange(
    sessionmaker: SessionMaker,
    user: CurrentUser,
    conversation_id: int | None,
    question: str,
    answer: str,
) -> int | None:
    """Save the question and answer together. Returns the conversation's id,
    or None if the conversation was deleted while the AI was answering."""
    async with sessionmaker() as session, session.begin():
        if conversation_id is None:
            conversation = Conversation(owner_id=user.id, title=make_title(question))
            session.add(conversation)
            await session.flush()  # asks the database to assign an id
        else:
            found = await session.get(Conversation, conversation_id)
            if found is None or found.owner_id != user.id:
                return None
            conversation = found
        conversation.updated_at = utc_now()
        session.add_all(
            [
                Message(conversation_id=conversation.id, role="user", content=question),
                Message(
                    conversation_id=conversation.id, role="assistant", content=answer
                ),
            ]
        )
    # Leaving `session.begin()` without an error commits (saves) everything.
    return conversation.id


async def stream_events(
    first: str,
    rest: AsyncIterator[str],
    sessionmaker: SessionMaker,
    user: CurrentUser,
    request: ChatRequest,
) -> AsyncIterator[str]:
    answer = first
    try:
        yield to_line(type="text", text=first)
        async for text in rest:
            answer += text
            yield to_line(type="text", text=text)
    except LLMError as error:
        _, message = explain(error)
        yield to_line(type="error", message=message)
        return

    conversation_id = await save_exchange(
        sessionmaker, user, request.conversation_id, request.content, answer
    )
    if conversation_id is None:
        yield to_line(type="error", message="This chat was deleted.")
    else:
        yield to_line(type="done", conversation_id=conversation_id)


@router.post("/chat")
async def chat(
    request: ChatRequest,
    provider: Annotated[LLMProvider, Depends(get_llm_provider)],
    sessionmaker: SessionMakerDep,
    user: CurrentUserDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> StreamingResponse:
    history = (
        await load_history(sessionmaker, request.conversation_id, user)
        if request.conversation_id is not None
        else []
    )

    # Count this message against the person's daily allowance before using the
    # AI. Checked after the chat lookup, so a wrong chat id doesn't use one up.
    async with sessionmaker() as session:
        allowed = await use_one_message(session, user.id, settings.daily_message_limit)
    if not allowed:
        raise HTTPException(
            429,
            f"You've used all {settings.daily_message_limit} messages for today. "
            "Your allowance resets at midnight UTC.",
        )
    question = ChatMessage(role="user", content=request.content)
    pieces = provider.stream_reply(SYSTEM_PROMPT, [*history, question])

    # Wait for the first piece before answering. Most failures (bad key, limit
    # reached) happen here, while we can still send a proper error status.
    try:
        first = await anext(pieces)
    except LLMError as error:
        status, message = explain(error)
        raise HTTPException(status, message) from error
    return StreamingResponse(
        stream_events(first, pieces, sessionmaker, user, request),
        media_type="application/x-ndjson",
    )
