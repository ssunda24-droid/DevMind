"""The "socket" every AI provider plugs into.

The rest of the app only knows about the names in this file, never about Groq.
"""

from collections.abc import AsyncIterator
from typing import Any, Literal, Protocol

from pydantic import BaseModel


class ChatMessage(BaseModel):
    # "system" is deliberately not allowed: the AI's instructions are set by our
    # server, never by stored or user-provided messages.
    role: Literal["user", "assistant"]
    content: str


class ToolSpec(BaseModel):
    """A tool on the AI's "menu": its name, what it does, and its inputs."""

    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema describing the inputs


class ToolCall(BaseModel):
    """The AI asking us to run a tool."""

    id: str
    name: str
    arguments: str  # JSON text written by the AI, e.g. '{"repo": "a/b"}'


class ToolCallsMessage(BaseModel):
    """In the conversation: the AI's turn where it asked for tools."""

    role: Literal["assistant"] = "assistant"
    content: str = ""
    tool_calls: list[ToolCall]


class ToolResultMessage(BaseModel):
    """In the conversation: what a tool returned, sent back to the AI."""

    role: Literal["tool"] = "tool"
    tool_call_id: str
    content: str


Message = ChatMessage | ToolCallsMessage | ToolResultMessage


class LLMProvider(Protocol):
    def stream_reply(
        self,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> AsyncIterator[str | ToolCall]:
        """Yield the AI's reply in pieces, as it is written.

        Text arrives as str pieces. If the AI wants tools run, ToolCall items
        come at the end instead of (or after) text. Yields at least one item,
        or raises LLMError; LLMError can also happen partway through.
        """
        ...


class LLMError(Exception):
    """The provider could not answer. The message is for our logs, not for users."""


class LLMRateLimitError(LLMError):
    """We sent too many requests; trying again later may work."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after  # seconds the provider asked us to wait


class LLMToolCallError(LLMError):
    """The provider rejected the AI's tool call (e.g. a required input was
    missing). The message says why; the AI can be told and try again."""


class LLMInputTooLongError(LLMError):
    """The conversation is too long for the provider to accept."""
