"""GroqProvider, tested against a pretend network: no key, internet or quota used."""

import asyncio
import json
from collections.abc import Callable

import httpx2
import pytest

from devmind_api.integrations.llm.base import (
    ChatMessage,
    LLMError,
    LLMInputTooLongError,
    LLMRateLimitError,
)
from devmind_api.integrations.llm.groq import GroqProvider


def ask(handler: Callable[[httpx2.Request], httpx2.Response]) -> str:
    provider = GroqProvider(
        api_key="test-key",
        model="test-model",
        transport=httpx2.MockTransport(handler),
    )
    messages = [ChatMessage(role="user", content="hello")]
    return asyncio.run(provider.reply("be nice", messages))


def test_sends_correct_request_and_returns_reply() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.headers["Authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        assert body["model"] == "test-model"
        assert body["messages"] == [
            {"role": "system", "content": "be nice"},
            {"role": "user", "content": "hello"},
        ]
        return httpx2.Response(200, json={"choices": [{"message": {"content": "hi!"}}]})

    assert ask(handler) == "hi!"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, LLMError),
        (413, LLMInputTooLongError),
        (429, LLMRateLimitError),
        (500, LLMError),
    ],
)
def test_http_errors(status: int, expected: type[LLMError]) -> None:
    with pytest.raises(expected):
        ask(lambda request: httpx2.Response(status))


@pytest.mark.parametrize("body", [{}, {"choices": [{"message": {"content": ""}}]}])
def test_unusable_reply(body: dict) -> None:
    with pytest.raises(LLMError):
        ask(lambda request: httpx2.Response(200, json=body))


def test_network_failure() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no internet")

    with pytest.raises(LLMError):
        ask(handler)
