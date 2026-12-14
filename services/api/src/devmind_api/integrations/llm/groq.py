"""Talks to Groq's chat API: https://console.groq.com/docs/api-reference"""

import json
from collections.abc import AsyncIterator

import httpx2

from devmind_api.integrations.llm.base import (
    ChatMessage,
    LLMError,
    LLMInputTooLongError,
    LLMRateLimitError,
)

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"


class GroqProvider:
    def __init__(
        self,
        api_key: str,
        model: str,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._transport = transport  # tests pass a fake network here

    async def stream_reply(
        self, system_prompt: str, messages: list[ChatMessage]
    ) -> AsyncIterator[str]:
        body = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                *(message.model_dump() for message in messages),
            ],
            # Caps thinking + answer together. Too low, and a hard question can
            # use it all on thinking, leaving an empty answer.
            "max_completion_tokens": 3000,
            "stream": True,
        }
        if self._model.startswith("openai/gpt-oss"):
            # Not every Groq model accepts this option.
            body["reasoning_effort"] = "low"
        got_text = False
        finish_reason = None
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
                        if not got_text:
                            raise LLMError(
                                "Groq sent an empty reply "
                                f"(finish_reason: {finish_reason}; "
                                "'length' means thinking used up the token limit)"
                            )
                        return
                    text, reason = self._parse_event(data)
                    finish_reason = reason or finish_reason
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
            raise LLMRateLimitError("Groq rate limit reached")
        if response.status_code == 413:
            raise LLMInputTooLongError("Conversation too long for Groq")
        if response.status_code == 401:
            raise LLMError("Groq rejected the API key. Check GROQ_API_KEY.")
        await response.aread()  # a streamed body must be read before using .text
        raise LLMError(f"Groq returned {response.status_code}: {response.text}")

    @staticmethod
    def _parse_event(data: str) -> tuple[str | None, str | None]:
        """Return (text, finish_reason); either can be missing from an event."""
        try:
            event = json.loads(data)
            if "error" in event:
                raise LLMError(f"Groq reported an error mid-reply: {event['error']}")
            # Some events carry no text, such as the model's reasoning or usage.
            if not event["choices"]:
                return None, None
            choice = event["choices"][0]
            return choice["delta"].get("content"), choice.get("finish_reason")
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
            raise LLMError("Groq sent a reply we could not understand") from error
