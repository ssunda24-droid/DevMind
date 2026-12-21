"""Chat endpoint: adds a message to a conversation and streams back the reply.

The reply comes from the agent, which may use tools (e.g. read GitHub code)
before answering. It is sent as one JSON object per line:
    {"type": "text", "text": "Hel"}             a piece of the answer (many)
    {"type": "step", "label": "📄 Reading …"}   the agent used a tool
    {"type": "done", "conversation_id": 7,      complete, and saved, with the
     "sources": [{"repo": …, "url": …}]}        parts of files the agent read
    {"type": "error", "message": "..."}         something broke partway through

The question and the answer are saved together, only once the answer is
complete. If anything fails, nothing is saved. Either way, the numbers about
the answer (AI calls, steps, time, how it ended) are saved (db/stats.py).
"""

import json
import logging
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from devmind_api.agents.loop import (
    AgentEvent,
    AllowanceUsedUp,
    Cite,
    Step,
    TextPiece,
    run_agent,
)
from devmind_api.agents.sources import Source, add_source, earlier_reading_note
from devmind_api.agents.tools import Tool, get_tools
from devmind_api.core.auth import CurrentUserDep
from devmind_api.core.config import Settings, get_settings
from devmind_api.db.database import SessionMaker, SessionMakerDep
from devmind_api.db.models import Conversation, Message, utc_now
from devmind_api.db.stats import AnswerTally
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
    "Answer clearly and briefly. You may use Markdown (lists, `code`, code "
    "blocks), but not images.\n\n"
    "You can explore public GitHub repositories with tools. Use them when a "
    "question is about a specific repository's code: use search_code (if you "
    "have it) to find where a name is used or defined, or list_files to see the "
    "layout, then read only the files you need. A long file is read in parts: "
    "to see more, use the next start_line, or `find` with the text you want; "
    "to collect every line with some text (e.g. all its imports), use "
    "grep_file. "
    "The files you read are listed under your answer automatically, so don't "
    "add a list of them yourself. If a tool returns an error, adjust and try "
    "again. For general programming questions, answer directly without tools.\n\n"
    "About a repository's code, only state what you saw in tool results. If "
    "you didn't find something, say so plainly; never fill gaps from memory or "
    "guess what the code probably contains."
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
) -> tuple[list[ChatMessage], list[Source]]:
    """The latest messages, and the files the agent read for those answers."""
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
        rows = list(reversed(newest_first.all()))
    sources: list[Source] = []
    for row in rows:
        for saved in row.sources or []:
            add_source(sources, Source.model_validate(saved))
    return [ChatMessage(role=m.role, content=m.content) for m in rows], sources


async def save_exchange(
    sessionmaker: SessionMaker,
    user: CurrentUser,
    conversation_id: int | None,
    question: str,
    answer: str,
    sources: list[Source],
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
                    conversation_id=conversation.id,
                    role="assistant",
                    content=answer,
                    sources=[s.model_dump(exclude={"url"}) for s in sources],
                ),
            ]
        )
    # Leaving `session.begin()` without an error commits (saves) everything.
    return conversation.id


def to_event_line(event: TextPiece | Step) -> str:
    if isinstance(event, TextPiece):
        return to_line(type="text", text=event.text)
    return to_line(type="step", label=event.label)


async def stream_events(
    first: AgentEvent,
    rest: AsyncIterator[AgentEvent],
    sessionmaker: SessionMaker,
    user: CurrentUser,
    request: ChatRequest,
    tally: AnswerTally,
) -> AsyncIterator[str]:
    try:
        async for line in answer_lines(first, rest, sessionmaker, user, request, tally):
            yield line
    finally:
        # Also runs when the person stops the answer (tally.outcome stays
        # "stopped"): the request is cancelled and this generator closed.
        await tally.save(sessionmaker)


async def answer_lines(
    first: AgentEvent,
    rest: AsyncIterator[AgentEvent],
    sessionmaker: SessionMaker,
    user: CurrentUser,
    request: ChatRequest,
    tally: AnswerTally,
) -> AsyncIterator[str]:
    async def all_events() -> AsyncIterator[AgentEvent]:
        yield first
        async for event in rest:
            yield event

    answer = ""
    sources: list[Source] = []
    try:
        async for event in all_events():
            if isinstance(event, Cite):
                add_source(sources, event.source)  # sent at the end, with "done"
                continue
            if isinstance(event, TextPiece):
                answer += event.text
                tally.answer_chars = len(answer)
            elif event.wait:
                tally.waits += 1
            else:
                tally.tool_steps += 1
            yield to_event_line(event)
    except LLMError as error:
        tally.outcome = "error"
        _, message = explain(error)
        yield to_line(type="error", message=message)
        return
    except AllowanceUsedUp:
        tally.outcome = "limit"
        yield to_line(
            type="error",
            message="You've used all your messages for today, so I had to stop "
            "before finishing. Your allowance resets at midnight UTC.",
        )
        return

    conversation_id = await save_exchange(
        sessionmaker, user, request.conversation_id, request.content, answer, sources
    )
    tally.conversation_id = conversation_id
    if conversation_id is None:
        tally.outcome = "deleted"
        yield to_line(type="error", message="This chat was deleted.")
    else:
        tally.outcome = "done"
        yield to_line(
            type="done",
            conversation_id=conversation_id,
            sources=[s.model_dump() for s in sources],
        )


@router.post("/chat")
async def chat(
    request: ChatRequest,
    provider: Annotated[LLMProvider, Depends(get_llm_provider)],
    sessionmaker: SessionMakerDep,
    user: CurrentUserDep,
    settings: Annotated[Settings, Depends(get_settings)],
    tools: Annotated[list[Tool], Depends(get_tools)],
) -> StreamingResponse:
    history, earlier_sources = (
        await load_history(sessionmaker, request.conversation_id, user)
        if request.conversation_id is not None
        else ([], [])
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

    tally = AnswerTally(
        owner_id=user.id,
        model=(
            f"{settings.groq_model} ({settings.groq_reasoning_effort})"
            if settings.llm_provider == "groq"
            else "fake"
        ),
        question=request.content,
        follow_up=request.conversation_id is not None,
        conversation_id=request.conversation_id,
    )

    async def allow_ai_call() -> bool:
        # Every further AI call the agent makes uses one more daily message.
        async with sessionmaker() as session:
            allowed = await use_one_message(
                session, user.id, settings.daily_message_limit
            )
        tally.ai_calls += allowed
        return allowed

    question = ChatMessage(role="user", content=request.content)
    events = run_agent(
        provider,
        SYSTEM_PROMPT + earlier_reading_note(earlier_sources),
        [*history, question],
        tools,
        settings.agent_max_steps,
        allow_ai_call,
    )

    # Wait for the first event before answering. Most failures (bad key, limit
    # reached) happen here, while we can still send a proper error status.
    try:
        first = await anext(events)
    except LLMError as error:
        tally.outcome = "error"
        await tally.save(sessionmaker)
        status, message = explain(error)
        raise HTTPException(status, message) from error
    return StreamingResponse(
        stream_events(first, events, sessionmaker, user, request, tally),
        media_type="application/x-ndjson",
    )
