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

HI = '{"choices": [{"delta": {"content": "hi"}}]}'
THERE = '{"choices": [{"delta": {"content": " there"}}]}'
REASONING = '{"choices": [{"delta": {"reasoning": "hmm"}}]}'
NO_CHOICES = '{"choices": []}'
ERROR = '{"error": {"message": "overloaded"}}'
OUT_OF_TOKENS = '{"choices": [{"delta": {}, "finish_reason": "length"}]}'
DONE = "[DONE]"


def ask(
    handler: Callable[[httpx2.Request], httpx2.Response], model: str = "test-model"
) -> list[str]:
    provider = GroqProvider(
        api_key="test-key",
        model=model,
        transport=httpx2.MockTransport(handler),
    )
    messages = [ChatMessage(role="user", content="hello")]

    async def collect() -> list[str]:
        return [piece async for piece in provider.stream_reply("be nice", messages)]

    return asyncio.run(collect())


def groq_sends(*events: str) -> httpx2.Response:
    return httpx2.Response(200, text="".join(f"data: {e}\n\n" for e in events))


def test_sends_correct_request_and_yields_pieces() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.headers["Authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        assert body["model"] == "test-model"
        assert body["stream"] is True
        assert body["messages"] == [
            {"role": "system", "content": "be nice"},
            {"role": "user", "content": "hello"},
        ]
        return groq_sends(REASONING, HI, THERE, NO_CHOICES, DONE)

    assert ask(handler) == ["hi", " there"]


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


@pytest.mark.parametrize(
    "events",
    [[DONE], [HI], [HI, ERROR], ["not json"], ["{}"]],
    ids=["empty reply", "cut off", "error mid-reply", "not json", "wrong shape"],
)
def test_bad_streams(events: list[str]) -> None:
    with pytest.raises(LLMError):
        ask(lambda request: groq_sends(*events))


def test_all_tokens_spent_on_thinking_is_explained() -> None:
    with pytest.raises(LLMError, match="finish_reason: length"):
        ask(lambda request: groq_sends(REASONING, OUT_OF_TOKENS, DONE))


@pytest.mark.parametrize(
    ("model", "effort"), [("openai/gpt-oss-120b", "low"), ("other-model", None)]
)
def test_low_thinking_only_for_models_that_support_it(
    model: str, effort: str | None
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert json.loads(request.content).get("reasoning_effort") == effort
        return groq_sends(HI, DONE)

    assert ask(handler, model=model) == ["hi"]


def test_network_failure() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no internet")

    with pytest.raises(LLMError):
        ask(handler)
