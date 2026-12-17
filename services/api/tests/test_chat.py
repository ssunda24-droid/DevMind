"""POST /chat: streamed replies, saving, history, bad input and AI failures."""

import json
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from devmind_api.integrations.llm.base import (
    ChatMessage,
    LLMError,
    LLMInputTooLongError,
    LLMRateLimitError,
)
from devmind_api.integrations.llm.factory import get_llm_provider


def chat(client: TestClient, content: str, conversation_id: int | None = None):
    return client.post(
        "/chat", json={"content": content, "conversation_id": conversation_id}
    )


def events(response) -> list[dict]:
    return [json.loads(line) for line in response.text.splitlines()]


def use_provider(client: TestClient, provider_class: type) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_llm_provider] = provider_class


def use_broken_provider(client: TestClient, pieces: list[str], error: LLMError) -> None:
    """Make the app use an AI that sends `pieces` and then fails."""

    class BrokenProvider:
        async def stream_reply(
            self, system_prompt: str, messages: list[ChatMessage], tools: object = None
        ) -> AsyncIterator[str]:
            for piece in pieces:
                yield piece
            raise error

    use_provider(client, BrokenProvider)


def test_new_chat_streams_reply_and_saves_it(client: TestClient) -> None:
    response = chat(client, "hello")

    assert response.status_code == 200
    *pieces, last = events(response)
    assert len(pieces) > 1
    assert "".join(p["text"] for p in pieces) == "(fake AI) You said: hello"
    assert last["type"] == "done"
    assert last["sources"] == []  # no files read

    saved = client.get(f"/conversations/{last['conversation_id']}").json()
    assert saved["title"] == "hello"
    assert saved["messages"] == [
        {"role": "user", "content": "hello", "sources": []},
        {"role": "assistant", "content": "(fake AI) You said: hello", "sources": []},
    ]


def test_continuing_a_chat_sends_saved_history_to_the_ai(client: TestClient) -> None:
    seen: list[list[ChatMessage]] = []

    class RecordingProvider:
        async def stream_reply(
            self, system_prompt: str, messages: list[ChatMessage], tools: object = None
        ) -> AsyncIterator[str]:
            seen.append(messages)
            yield f"answer {len(seen)}"

    use_provider(client, RecordingProvider)

    conversation_id = events(chat(client, "first"))[-1]["conversation_id"]
    chat(client, "second", conversation_id)

    assert [(m.role, m.content) for m in seen[1]] == [
        ("user", "first"),
        ("assistant", "answer 1"),
        ("user", "second"),
    ]


def test_ai_sees_only_recent_history(client: TestClient) -> None:
    seen: list[list[ChatMessage]] = []

    class RecordingProvider:
        async def stream_reply(
            self, system_prompt: str, messages: list[ChatMessage], tools: object = None
        ) -> AsyncIterator[str]:
            seen.append(messages)
            yield "ok"

    use_provider(client, RecordingProvider)
    conversation_id = events(chat(client, "q0"))[-1]["conversation_id"]
    for i in range(1, 8):
        chat(client, f"q{i}", conversation_id)

    last_call = seen[-1]
    assert len(last_call) == 11  # 10 earlier messages + the new question
    assert last_call[0].role == "user"
    assert last_call[-1].content == "q7"


def test_long_first_message_gets_short_title(client: TestClient) -> None:
    conversation_id = events(chat(client, "word " * 50))[-1]["conversation_id"]

    title = client.get(f"/conversations/{conversation_id}").json()["title"]

    assert len(title) <= 60
    assert title.endswith("…")


def test_unknown_conversation_is_404(client: TestClient) -> None:
    assert chat(client, "hello", conversation_id=999).status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"content": ""},
        {"content": "x" * 4001},
        {"conversation_id": "abc", "content": "hi"},
        {},
    ],
    ids=["empty text", "too long", "bad id", "missing content"],
)
def test_chat_rejects_bad_input(client: TestClient, body: dict) -> None:
    assert client.post("/chat", json=body).status_code == 422


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (LLMRateLimitError("secret detail"), 429),
        (LLMInputTooLongError("secret detail"), 413),
        (LLMError("secret detail"), 502),
    ],
)
def test_failure_before_any_text_gives_error_status(
    client: TestClient, error: LLMError, status: int
) -> None:
    use_broken_provider(client, pieces=[], error=error)

    response = chat(client, "hello")

    assert response.status_code == status
    assert "secret detail" not in response.text
    assert client.get("/conversations").json() == []  # nothing saved


def test_failure_partway_sends_error_event_and_saves_nothing(
    client: TestClient,
) -> None:
    use_broken_provider(client, pieces=["Hel"], error=LLMError("secret detail"))

    response = chat(client, "hello")

    assert [event["type"] for event in events(response)] == ["text", "error"]
    assert "secret detail" not in response.text
    assert client.get("/conversations").json() == []


def test_agent_steps_are_streamed_and_each_ai_call_is_counted(
    client: TestClient,
) -> None:
    from devmind_api.agents.tools import get_tools, github_tools
    from devmind_api.integrations.github import GitHubClient
    from tests.scripted import ScriptedProvider, call, fake_github

    provider = ScriptedProvider(
        [call("read_file", repo="owner/repo", path="README.md")],
        ["The README has 400 lines."],
    )
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_llm_provider] = lambda: provider
    app.dependency_overrides[get_tools] = lambda: github_tools(
        GitHubClient(transport=fake_github())
    )

    result = events(chat(client, "How long is the README in owner/repo?"))

    assert result[0] == {"type": "step", "label": "📄 Reading owner/repo/README.md"}
    assert result[1] == {"type": "text", "text": "The README has 400 lines."}
    assert result[-1]["type"] == "done"
    assert client.get("/usage").json()["used"] == 2  # two AI calls

    saved = client.get(f"/conversations/{result[-1]['conversation_id']}").json()
    assert saved["messages"][-1]["content"] == "The README has 400 lines."


def test_answers_cite_the_files_the_agent_read(client: TestClient) -> None:
    from devmind_api.agents.tools import get_tools, github_tools
    from devmind_api.integrations.github import GitHubClient
    from tests.scripted import ScriptedProvider, call, fake_github

    provider = ScriptedProvider(
        [call("read_file", repo="owner/repo", path="README.md")],
        [call("read_file", repo="owner/repo", path="README.md", start_line=81)],
        [call("read_file", repo="owner/repo", path="missing.py")],  # fails
        ["Done."],
    )
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_llm_provider] = lambda: provider
    app.dependency_overrides[get_tools] = lambda: github_tools(
        GitHubClient(transport=fake_github())
    )

    done = events(chat(client, "Summarize owner/repo's README"))[-1]

    # Two reads of the same file join into one source; the failed read is
    # not cited.
    readme = {
        "repo": "owner/repo",
        "path": "README.md",
        "start_line": 1,
        "end_line": 160,
        "url": "https://github.com/owner/repo/blob/HEAD/README.md?plain=1#L1-L160",
    }
    assert done["sources"] == [readme]

    saved = client.get(f"/conversations/{done['conversation_id']}").json()
    assert saved["messages"][-1]["sources"] == [readme]  # still there later
    assert saved["messages"][0]["sources"] == []  # the question has none


def test_follow_ups_are_told_which_files_were_read_before(client: TestClient) -> None:
    from devmind_api.agents.tools import get_tools, github_tools
    from devmind_api.integrations.github import GitHubClient
    from tests.scripted import ScriptedProvider, call, fake_github

    provider = ScriptedProvider(
        [call("read_file", repo="owner/repo", path="README.md")],
        ["The README lists lines."],
        ["Follow-up answer."],
        ["Another chat."],
    )
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_llm_provider] = lambda: provider
    app.dependency_overrides[get_tools] = lambda: github_tools(
        GitHubClient(transport=fake_github())
    )

    first = events(chat(client, "What's in owner/repo's README?"))[-1]
    assert "Files you read" not in provider.system_prompts[0]  # nothing yet

    events(chat(client, "And what's after that?", first["conversation_id"]))
    assert provider.system_prompts[2].endswith("\n- owner/repo: README.md lines 1-80")

    events(chat(client, "Unrelated new chat"))  # other chats don't get the note
    assert "Files you read" not in provider.system_prompts[3]
