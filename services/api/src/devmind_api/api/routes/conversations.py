"""Saved conversations: list them, open one, delete one."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, select

from devmind_api.db.database import SessionDep
from devmind_api.db.models import Conversation, Message
from devmind_api.integrations.llm.base import ChatMessage

router = APIRouter(tags=["conversations"])


class ConversationSummary(BaseModel):
    id: int
    title: str


class ConversationDetail(ConversationSummary):
    messages: list[ChatMessage]


@router.get("/conversations")
async def list_conversations(session: SessionDep) -> list[ConversationSummary]:
    rows = await session.scalars(
        select(Conversation)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .limit(100)
    )
    return [ConversationSummary(id=c.id, title=c.title) for c in rows]


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: int, session: SessionDep
) -> ConversationDetail:
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(404, "Conversation not found")
    rows = await session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id)
    )
    return ConversationDetail(
        id=conversation.id,
        title=conversation.title,
        messages=[ChatMessage(role=m.role, content=m.content) for m in rows],
    )


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: int, session: SessionDep) -> None:
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(404, "Conversation not found")
    # Delete the messages first: they point at the conversation.
    await session.execute(
        delete(Message).where(Message.conversation_id == conversation_id)
    )
    await session.delete(conversation)
    await session.commit()
