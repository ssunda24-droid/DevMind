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
    LLMToolCallError,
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
    handler: Callable[[httpx2.Request], httpx2.Response],
    model: str = "test-model",
    **options: str,
) -> list[str]:
    provider = GroqProvider(
        api_key="test-key",
        model=model,
        transport=httpx2.MockTransport(handler),
        **options,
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
    ("model", "chosen", "sent"),
    [
        ("openai/gpt-oss-120b", None, "low"),  # the default
        ("openai/gpt-oss-120b", "medium", "medium"),
        ("other-model", "medium", None),  # not every model accepts it
    ],
)
def test_thinking_effort_is_sent_only_to_models_that_support_it(
    model: str, chosen: str | None, sent: str | None
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert json.loads(request.content).get("reasoning_effort") == sent
        return groq_sends(HI, DONE)

    extra = {"reasoning_effort": chosen} if chosen else {}
    assert ask(handler, model=model, **extra) == ["hi"]


def test_network_failure() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no internet")

    with pytest.raises(LLMError):
        ask(handler)


def test_tools_are_offered_and_tool_calls_are_returned() -> None:
    from devmind_api.integrations.llm.base import ToolCall, ToolSpec

    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        assert body["tools"][0]["function"]["name"] == "read_file"
        assert body["tool_choice"] == "auto"
        # Groq may send one tool call split across several events.
        return groq_sends(
            '{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_1",'
            ' "function": {"name": "read_file", "arguments": "{\\"path\\": "}}]}}]}',
            '{"choices": [{"delta": {"tool_calls": [{"index": 0,'
            ' "function": {"arguments": "\\"a.py\\"}"}}]},'
            ' "finish_reason": "tool_calls"}]}',
            DONE,
        )

    provider = GroqProvider("k", "m", transport=httpx2.MockTransport(handler))
    spec = ToolSpec(name="read_file", description="d", parameters={"type": "object"})

    async def collect():
        return [
            item
            async for item in provider.stream_reply(
                "s", [ChatMessage(role="user", content="hi")], [spec]
            )
        ]

    assert asyncio.run(collect()) == [
        ToolCall(id="call_1", name="read_file", arguments='{"path": "a.py"}')
    ]


def test_tool_turns_are_sent_in_groqs_format() -> None:
    from devmind_api.integrations.llm.base import (
        ToolCall,
        ToolCallsMessage,
        ToolResultMessage,
    )
    from devmind_api.integrations.llm.groq import to_groq

    asked = ToolCallsMessage(
        tool_calls=[ToolCall(id="c1", name="list_files", arguments="{}")]
    )

    assert to_groq(asked) == {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": "c1",
                "type": "function",
                "function": {"name": "list_files", "arguments": "{}"},
            }
        ],
    }
    assert to_groq(ToolResultMessage(tool_call_id="c1", content="ok")) == {
        "role": "tool",
        "tool_call_id": "c1",
        "content": "ok",
    }


def test_rate_limit_says_how_long_to_wait() -> None:
    with pytest.raises(LLMRateLimitError) as caught:
        ask(lambda request: httpx2.Response(429, headers={"retry-after": "7"}))

    assert caught.value.retry_after == 7


TOOL_USE_FAILED = {
    "message": "parameters for tool search_code did not match schema: "
    "missing properties: 'repo'",
    "type": "invalid_request_error",
    "code": "tool_use_failed",
}


def test_rejected_tool_call_mid_reply_is_reported_as_such() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return groq_sends(json.dumps({"error": TOOL_USE_FAILED}))

    with pytest.raises(LLMToolCallError, match="missing properties: 'repo'"):
        ask(handler)


def test_rejected_tool_call_before_the_reply_is_reported_as_such() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(400, json={"error": TOOL_USE_FAILED})

    with pytest.raises(LLMToolCallError, match="missing properties: 'repo'"):
        ask(handler)


def test_unreadable_output_is_reported_as_a_rejected_tool_call() -> None:
    # Seen live on 2026-12-17: the AI wrote plain text where a call should be.
    error = {
        "message": "Parsing failed. The model generated output that could not "
        "be parsed.",
        "type": "invalid_request_error",
        "code": "output_parse_failed",
    }

    def handler(request: httpx2.Request) -> httpx2.Response:
        return groq_sends(json.dumps({"error": error}))

    with pytest.raises(LLMToolCallError, match="Parsing failed"):
        ask(handler)


def test_other_bad_requests_are_ordinary_errors() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(400, json={"error": {"code": "something_else"}})

    with pytest.raises(LLMError) as caught:
        ask(handler)
    assert not isinstance(caught.value, LLMToolCallError)
