"""Talks to Groq's chat API: https://console.groq.com/docs/api-reference"""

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

    async def reply(self, system_prompt: str, messages: list[ChatMessage]) -> str:
        body = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                *(message.model_dump() for message in messages),
            ],
            # Caps the answer length, which also protects the free daily quota.
            "max_completion_tokens": 1024,
        }
        try:
            async with httpx2.AsyncClient(
                transport=self._transport, timeout=30
            ) as client:
                response = await client.post(
                    GROQ_CHAT_URL,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json=body,
                )
        except httpx2.HTTPError as error:
            raise LLMError(f"Could not reach Groq: {error!r}") from error

        if response.status_code == 429:
            raise LLMRateLimitError("Groq rate limit reached")
        if response.status_code == 413:
            raise LLMInputTooLongError("Conversation too long for Groq")
        if response.status_code == 401:
            raise LLMError("Groq rejected the API key. Check GROQ_API_KEY.")
        if response.status_code != 200:
            raise LLMError(f"Groq returned {response.status_code}: {response.text}")

        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise LLMError("Groq sent a reply we could not understand") from error
        if not content:
            raise LLMError("Groq sent an empty reply")
        return content
