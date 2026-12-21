"""Talks to Groq's chat API: https://console.groq.com/docs/api-reference"""

import json
from collections.abc import AsyncIterator

import httpx2

from devmind_api.integrations.llm.base import (
    LLMError,
    LLMInputTooLongError,
    LLMRateLimitError,
    LLMToolCallError,
    Message,
    ToolCall,
    ToolCallsMessage,
    ToolSpec,
)

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"


def to_groq(message: Message) -> dict:
    """Our message shapes, in the format Groq (and OpenAI) expect."""
    if isinstance(message, ToolCallsMessage):
        return {
            "role": "assistant",
            "content": message.content,
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments},
                }
                for call in message.tool_calls
            ],
        }
    return message.model_dump()


class GroqProvider:
    def __init__(
        self,
        api_key: str,
        model: str,
        transport: httpx2.AsyncBaseTransport | None = None,
        reasoning_effort: str = "low",
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._reasoning_effort = reasoning_effort
        self._transport = transport  # tests pass a fake network here

    async def stream_reply(
        self,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> AsyncIterator[str | ToolCall]:
        body: dict = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                *(to_groq(message) for message in messages),
            ],
            # Caps thinking + answer together. Too low, and a hard question can
            # use it all on thinking, leaving an empty answer.
            "max_completion_tokens": 3000,
            "stream": True,
        }
        if tools:
            body["tools"] = [
                {"type": "function", "function": tool.model_dump()} for tool in tools
            ]
            body["tool_choice"] = "auto"  # the AI decides whether to use them
        if self._model.startswith("openai/gpt-oss"):
            # Not every Groq model accepts this option.
            body["reasoning_effort"] = self._reasoning_effort
        got_text = False
        finish_reason = None
        # Tool requests can arrive split over several events; build them up here.
        calls: dict[int, dict[str, str]] = {}
        try:
            async with (
                httpx2.AsyncClient(transport=self._transport, timeout=30) as client,
                client.stream(
                    "POST",
                    GROQ_CHAT_URL,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json=body,
                ) as response,
            ):
                await self._raise_for_status(response)
                async for line in response.aiter_lines():
                    # Groq sends lines like `data: {...}`, then `data: [DONE]`.
                    if not line.startswith("data:"):
                        continue
                    data = line.removeprefix("data:").strip()
                    if data == "[DONE]":
                        if calls:
                            for _, call in sorted(calls.items()):
                                yield ToolCall(**call)
                            return
                        if not got_text:
                            raise LLMError(
                                "Groq sent an empty reply "
                                f"(finish_reason: {finish_reason}; "
                                "'length' means thinking used up the token limit)"
                            )
                        return
                    text, reason, tool_deltas = self._parse_event(data)
                    finish_reason = reason or finish_reason
                    for delta in tool_deltas:
                        call = calls.setdefault(
                            delta.get("index", 0),
                            {"id": "", "name": "", "arguments": ""},
                        )
                        function = delta.get("function") or {}
                        call["id"] = delta.get("id") or call["id"]
                        call["name"] += function.get("name") or ""
                        call["arguments"] += function.get("arguments") or ""
                    if text:
                        got_text = True
                        yield text
        except httpx2.HTTPError as error:
            raise LLMError(f"Connection to Groq failed: {error!r}") from error
        raise LLMError("Groq stopped before finishing its reply")

    @staticmethod
    async def _raise_for_status(response: httpx2.Response) -> None:
        if response.status_code == 200:
            return
        if response.status_code == 429:
            try:
                retry_after = float(response.headers.get("retry-after", ""))
            except ValueError:
                retry_after = None
            raise LLMRateLimitError("Groq rate limit reached", retry_after)
        if response.status_code == 413:
            raise LLMInputTooLongError("Conversation too long for Groq")
        if response.status_code == 401:
            raise LLMError("Groq rejected the API key. Check GROQ_API_KEY.")
        await response.aread()  # a streamed body must be read before using .text
        if response.status_code == 400:
            try:
                raise_tool_call_error(response.json().get("error", {}))
            except ValueError:  # not JSON
                pass
        raise LLMError(f"Groq returned {response.status_code}: {response.text}")

    @staticmethod
    def _parse_event(data: str) -> tuple[str | None, str | None, list[dict]]:
        """Return (text, finish_reason, tool call pieces) from one event."""
        try:
            event = json.loads(data)
            if "error" in event:
                raise_tool_call_error(event["error"])
                raise LLMError(f"Groq reported an error mid-reply: {event['error']}")
            # Some events carry no text, such as the model's reasoning or usage.
            if not event["choices"]:
                return None, None, []
            choice = event["choices"][0]
            delta = choice["delta"]
            return (
                delta.get("content"),
                choice.get("finish_reason"),
                delta.get("tool_calls") or [],
            )
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
            raise LLMError("Groq sent a reply we could not understand") from error


# Groq checks the AI's output itself and stops the reply with one of these when
# a tool call is wrong ("tool_use_failed": inputs don't match the schema) or
# can't be read at all ("output_parse_failed", e.g. plain text where a tool
# call should be). Both are the AI's mistakes, which it can correct.
REJECTED_OUTPUT = {"tool_use_failed", "output_parse_failed"}


def raise_tool_call_error(error: object) -> None:
    """Raise LLMToolCallError if Groq rejected the AI's tool call, so the agent
    can tell the AI and let it try again."""
    if isinstance(error, dict) and error.get("code") in REJECTED_OUTPUT:
        raise LLMToolCallError(str(error.get("message", "invalid tool call")))
