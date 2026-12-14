"""The "socket" every AI provider plugs into.

The rest of the app only knows about the names in this file, never about Groq.
"""

from typing import Literal, Protocol

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    # "system" is deliberately not allowed: the AI's instructions are set by our
    # server, so a browser must not be able to send its own.
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=16_000)


class LLMProvider(Protocol):
    async def reply(self, system_prompt: str, messages: list[ChatMessage]) -> str:
        """Return the AI's answer to the conversation, or raise LLMError."""
        ...


class LLMError(Exception):
    """The provider could not answer. The message is for our logs, not for users."""


class LLMRateLimitError(LLMError):
    """We sent too many requests; trying again later may work."""


class LLMInputTooLongError(LLMError):
    """The conversation is too long for the provider to accept."""
