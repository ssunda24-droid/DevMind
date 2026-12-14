"""A pretend AI: free, offline, and always gives the same answer. Great for tests."""

from devmind_api.integrations.llm.base import ChatMessage


class FakeProvider:
    async def reply(self, system_prompt: str, messages: list[ChatMessage]) -> str:
        return f"(fake AI) You said: {messages[-1].content}"
