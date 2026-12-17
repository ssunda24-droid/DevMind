"""Answer stats: every /chat answer saves what it cost and how it ended."""

from collections.abc import AsyncIterator

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from devmind_api.agents.loop import AgentEvent, TextPiece
from devmind_api.agents.tools import get_tools, github_tools
from devmind_api.api.routes.chat import ChatRequest, stream_events
from devmind_api.core.config import Settings
from devmind_api.db.models import AnswerStat
from devmind_api.db.report import load, summarize
from devmind_api.db.stats import AnswerTally, question_hash
from devmind_api.integrations.github import GitHubClient
from devmind_api.integrations.llm.base import LLMError, LLMRateLimitError
from devmind_api.integrations.llm.factory import get_llm_provider
from tests.conftest import ALICE
from tests.scripted import ScriptedProvider, call, fake_github
from tests.test_chat import chat, events, use_broken_provider


def stats(client: TestClient) -> list[AnswerStat]:
    async def read() -> list[AnswerStat]:
        async with client.app.state.sessionmaker() as session:
            return list(await session.scalars(select(AnswerStat)))

    assert client.portal is not None
    return client.portal.call(read)


def use_script(client: TestClient, provider: ScriptedProvider) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_llm_provider] = lambda: provider
    app.dependency_overrides[get_tools] = lambda: github_tools(
        GitHubClient(transport=fake_github())
    )


def test_a_finished_answer_saves_its_costs(client: TestClient) -> None:
    use_script(
        client,
        ScriptedProvider(
            LLMRateLimitError("busy", retry_after=0.01),  # one wait
            [call("read_file", repo="owner/repo", path="README.md")],
            ["400 lines."],
        ),
    )

    done = events(chat(client, "How long is the README?"))[-1]

    [stat] = stats(client)
    assert stat.outcome == "done"
    assert stat.owner_id == ALICE.id
    assert stat.conversation_id == done["conversation_id"]
    assert stat.model == "fake"
    assert (stat.ai_calls, stat.tool_steps, stat.waits) == (2, 1, 1)
    assert stat.answer_chars == len("400 lines.")
    assert stat.follow_up is False
    assert stat.seconds >= 0


def test_questions_get_the_same_fingerprint_despite_case_and_spaces(
    client: TestClient,
) -> None:
    first = events(chat(client, "What is  FastAPI?"))[-1]
    chat(client, "what is fastapi?", first["conversation_id"])

    one, two = stats(client)
    assert one.question_hash == two.question_hash == question_hash("what is fastapi?")
    assert "fastapi" not in one.question_hash  # the words themselves aren't kept
    assert (one.follow_up, two.follow_up) == (False, True)


def test_failures_are_saved_with_their_outcome(client: TestClient) -> None:
    use_broken_provider(client, ["Hel"], LLMError("broke partway"))
    chat(client, "a")
    use_broken_provider(client, [], LLMError("broke before any text"))
    assert chat(client, "b").status_code == 502

    partway, before = stats(client)
    assert (partway.outcome, partway.answer_chars) == ("error", 3)
    assert (before.outcome, before.answer_chars) == ("error", 0)
    assert partway.conversation_id is None  # nothing was saved


def test_running_out_of_messages_mid_answer_is_saved(
    client: TestClient, settings: Settings
) -> None:
    settings.daily_message_limit = 1  # the first AI call uses the only one
    use_script(
        client,
        ScriptedProvider([call("list_files", repo="owner/repo")], ["Never sent."]),
    )

    chat(client, "What is in owner/repo?")

    [stat] = stats(client)
    assert (stat.outcome, stat.ai_calls, stat.tool_steps) == ("limit", 1, 1)


def test_a_stopped_answer_is_saved_as_stopped(client: TestClient) -> None:
    # Like pressing Stop: the server closes the reply partway through.
    async def endless() -> AsyncIterator[AgentEvent]:
        while True:
            yield TextPiece("more ")

    async def stop_after_two_lines() -> None:
        tally = AnswerTally(
            owner_id=ALICE.id, model="fake", question="q", follow_up=False
        )
        lines = stream_events(
            TextPiece("start "),
            endless(),
            client.app.state.sessionmaker,
            ALICE,
            ChatRequest(content="q"),
            tally,
        )
        await anext(lines)
        await anext(lines)
        await lines.aclose()

    assert client.portal is not None
    client.portal.call(stop_after_two_lines)

    [stat] = stats(client)
    assert stat.outcome == "stopped"
    assert stat.answer_chars == len("start more ")


def test_report_sums_up_answers_and_counts_repeated_first_questions(
    client: TestClient, settings: Settings
) -> None:
    first = events(chat(client, "What is FastAPI?"))[-1]
    chat(client, "What is FastAPI?", first["conversation_id"])  # follow-up
    chat(client, "what is fastapi?")  # a new chat, same question: a repeat
    chat(client, "Something else")

    assert client.portal is not None
    loaded = client.portal.call(load, settings.database_url, 7)
    report = summarize(loaded, 7).splitlines()

    assert report[0] == "Answers in the last 7 days: 4 (done 4)"
    assert report[3].split() == ["AI", "calls", "1.0", "1.0", "1.0", "1.0"]
    assert "Groq requests (AI calls + waits): 4" in report
    assert (
        "Repeats: 1 of 3 new-chat questions (33%) were asked before, word for "
        "word. Follow-ups (1) aren't counted."
    ) in report
    assert report[-1] == "Models: fake (4)"
    assert summarize([], 7) == "No answers in the last 7 days."
