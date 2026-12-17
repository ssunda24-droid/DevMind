"""Database tables. Each class is a table; each attribute is a column."""

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from devmind_api.db.database import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    # The Firebase user id of the person who owns this chat.
    owner_id: Mapped[str] = mapped_column(String(128), index=True)
    title: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    # Changes on every new message, so the most recent chats can be listed first.
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, index=True)


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Which conversation this message belongs to (a "foreign key").
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id"), index=True
    )
    role: Mapped[str] = mapped_column(String(20))  # "user" or "assistant"
    content: Mapped[str] = mapped_column(Text)
    # Files the agent read for this answer (agents/sources.py); None for
    # messages saved before sources existed, and for questions.
    sources: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class DailyUsage(Base):
    """How many chat messages each person has sent on each day (UTC)."""

    __tablename__ = "daily_usage"

    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    day: Mapped[date] = mapped_column(primary_key=True)
    count: Mapped[int]


class AnswerStat(Base):
    """What one /chat answer cost and how it ended, to see which answers are
    expensive and how often questions repeat (db/stats.py)."""

    __tablename__ = "answer_stats"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), index=True)
    # No foreign key: the numbers are kept when a chat is deleted.
    conversation_id: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(default=utc_now, index=True)
    # "done", "stopped" (the person left or pressed Stop), "error", "limit"
    # (daily messages ran out mid-answer) or "deleted" (chat deleted meanwhile).
    outcome: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(100))
    # A fingerprint of the question (SHA-256 of its words in lower case), to
    # count repeats without keeping another copy of what people asked.
    question_hash: Mapped[str] = mapped_column(String(64), index=True)
    follow_up: Mapped[bool]  # asked in an existing chat (depends on context)
    ai_calls: Mapped[int]  # daily messages used
    tool_steps: Mapped[int]
    waits: Mapped[int]  # times Groq said "busy" and we waited (extra requests)
    seconds: Mapped[float]
    answer_chars: Mapped[int]
