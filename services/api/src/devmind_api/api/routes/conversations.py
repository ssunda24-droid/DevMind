"""Saved conversations: list them, open one, delete one."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from devmind_api.agents.sources import Source
from devmind_api.core.auth import CurrentUserDep
from devmind_api.db.database import SessionDep
from devmind_api.db.models import Conversation, Message
from devmind_api.integrations.llm.base import ChatMessage

router = APIRouter(tags=["conversations"])


class ConversationSummary(BaseModel):
    id: int
    title: str


class SavedMessage(ChatMessage):
    sources: list[Source] = Field(default_factory=list)  # files the agent read


class ConversationDetail(ConversationSummary):
    messages: list[SavedMessage]


async def find_own_conversation(
    session: SessionDep, conversation_id: int, user: CurrentUserDep
) -> Conversation:
    conversation = await session.get(Conversation, conversation_id)
    # Someone else's chat gets the same answer as a missing one, so nobody can
    # find out which chat ids exist.
    if conversation is None or conversation.owner_id != user.id:
        raise HTTPException(404, "Conversation not found")
    return conversation


@router.get("/conversations")
async def list_conversations(
    session: SessionDep, user: CurrentUserDep
) -> list[ConversationSummary]:
    rows = await session.scalars(
        select(Conversation)
        .where(Conversation.owner_id == user.id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .limit(100)
    )
    return [ConversationSummary(id=c.id, title=c.title) for c in rows]


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: int, session: SessionDep, user: CurrentUserDep
) -> ConversationDetail:
    conversation = await find_own_conversation(session, conversation_id, user)
    rows = await session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id)
    )
    return ConversationDetail(
        id=conversation.id,
        title=conversation.title,
        messages=[
            SavedMessage(
                role=m.role,
                content=m.content,
                sources=[Source.model_validate(s) for s in m.sources or []],
            )
            for m in rows
        ],
    )


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: int, session: SessionDep, user: CurrentUserDep
) -> None:
    conversation = await find_own_conversation(session, conversation_id, user)
    # Delete the messages first: they point at the conversation.
    await session.execute(
        delete(Message).where(Message.conversation_id == conversation_id)
    )
    await session.delete(conversation)
    await session.commit()
