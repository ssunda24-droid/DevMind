"""A pretend AI: free, offline, and always gives the same answer. Great for tests."""

import asyncio
from collections.abc import AsyncIterator

from devmind_api.integrations.llm.base import Message, ToolCall, ToolSpec


class FakeProvider:
    async def stream_reply(
        self,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> AsyncIterator[str | ToolCall]:
        # Never uses tools: it just echoes the last thing the user said.
        answer = f"(fake AI) You said: {messages[-1].content}"
        for index, word in enumerate(answer.split(" ")):
            await asyncio.sleep(0.03)  # so you can see the words arrive
            yield word if index == 0 else f" {word}"
