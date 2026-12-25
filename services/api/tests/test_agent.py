"""The agent loop, with a scripted AI and a pretend GitHub."""

import asyncio

import pytest

from devmind_api.agents.loop import (
    AllowanceUsedUp,
    Cite,
    Step,
    TextPiece,
    run_agent,
)
from devmind_api.agents.prompts import REPEATED, TRIMMED
from devmind_api.agents.sources import Source
from devmind_api.agents.tools import github_tools
from devmind_api.integrations.github import GitHubClient
from devmind_api.integrations.llm.base import (
    ChatMessage,
    LLMRateLimitError,
    LLMToolCallError,
    ToolCall,
    ToolCallsMessage,
    ToolResultMessage,
)
from tests.scripted import ScriptedProvider, call, fake_github

QUESTION = [ChatMessage(role="user", content="What is in owner/repo?")]
TOOLS = github_tools(GitHubClient(transport=fake_github()))


def run(provider: ScriptedProvider, max_steps: int = 8, allowance: int = 100):
    remaining = [allowance]

    async def allow_ai_call() -> bool:
        remaining[0] -= 1
        return remaining[0] >= 0

    async def collect():
        return [
            event
            async for event in run_agent(
                provider, "system", QUESTION, TOOLS, max_steps, allow_ai_call
            )
        ]

    return asyncio.run(collect())


def test_search_is_only_offered_with_a_token() -> None:
    def names(can_search: bool) -> list[str]:
        client = GitHubClient(transport=fake_github())
        return [tool.name for tool in github_tools(client, can_search)]

    assert names(can_search=False) == [
        "list_files",
        "find_files",
        "read_file",
        "grep_file",
    ]
    assert names(can_search=True) == [
        "list_files",
        "find_files",
        "read_file",
        "grep_file",
        "search_code",
    ]


def test_search_results_go_to_the_ai_but_are_not_cited() -> None:
    tools = github_tools(GitHubClient(token="t", transport=fake_github()), True)
    provider = ScriptedProvider(
        [call("search_code", repo="owner/repo", query="line")],
        ["It's in README.md."],
    )

    async def collect():
        async def allow() -> bool:
            return True

        return [e async for e in run_agent(provider, "s", QUESTION, tools, 8, allow)]

    events = asyncio.run(collect())

    assert events[0] == Step("🔎 Searching owner/repo for “line”")
    assert not any(isinstance(e, Cite) for e in events)  # only reads are cited
    assert "README.md" in provider.received[1][0][-1].content


def test_found_file_names_go_to_the_ai_but_are_not_cited() -> None:
    tools = github_tools(GitHubClient(transport=fake_github()))  # no token needed
    provider = ScriptedProvider(
        [call("find_files", repo="owner/repo", name="defs")],
        ["It's src/defs.py."],
    )

    async def collect():
        async def allow() -> bool:
            return True

        return [e async for e in run_agent(provider, "s", QUESTION, tools, 8, allow)]

    events = asyncio.run(collect())

    assert events[0] == Step("🗂️ Finding files named “defs” in owner/repo")
    assert not any(isinstance(e, Cite) for e in events)  # a list of names, not code
    assert "src/defs.py" in provider.received[1][0][-1].content


def test_answers_directly_when_no_tool_is_needed() -> None:
    provider = ScriptedProvider(["Hello", " there"])

    assert run(provider) == [TextPiece("Hello"), TextPiece(" there")]
    assert len(provider.received) == 1
    assert {t.name for t in provider.received[0][1]} == {
        "list_files",
        "find_files",
        "read_file",
        "grep_file",
    }


def test_runs_a_tool_and_gives_the_result_back_to_the_ai() -> None:
    provider = ScriptedProvider(
        [call("list_files", repo="owner/repo")],
        ["It has a src folder and a README."],
    )

    events = run(provider)

    assert events == [
        Step("📂 Listing owner/repo"),
        TextPiece("It has a src folder and a README."),
    ]
    second_turn, _ = provider.received[1]
    assert isinstance(second_turn[-2], ToolCallsMessage)
    result = second_turn[-1]
    assert isinstance(result, ToolResultMessage)
    assert result.tool_call_id == "c1"
    assert "README.md (120 bytes)" in result.content


def test_files_read_are_cited_but_listings_and_errors_are_not() -> None:
    provider = ScriptedProvider(
        [call("list_files", repo="owner/repo")],
        [call("read_file", repo="owner/repo", path="nope.py")],
        [call("read_file", repo="owner/repo", path="README.md")],
        ["Answer."],
    )

    cites = [e.source for e in run(provider) if isinstance(e, Cite)]

    assert cites == [
        Source(repo="owner/repo", path="README.md", start_line=1, end_line=80)
    ]


def test_text_from_different_steps_is_kept_apart() -> None:
    provider = ScriptedProvider(
        ["Let me look.", call("list_files", repo="owner/repo")],
        ["Found it."],
    )

    text = "".join(e.text for e in run(provider) if isinstance(e, TextPiece))

    assert text == "Let me look.\n\nFound it."


@pytest.mark.parametrize(
    ("bad_call", "expected"),
    [
        (call("delete_everything"), "no tool called 'delete_everything'"),
        (call("read_file", repo="owner/repo"), "invalid inputs for read_file: path"),
        (call("read_file", repo="owner/repo", path="nope.py"), "Not found"),
    ],
    ids=["unknown tool", "missing input", "tool error"],
)
def test_ai_mistakes_go_back_to_the_ai_so_it_can_recover(bad_call, expected) -> None:
    provider = ScriptedProvider([bad_call], ["Sorry, let me answer anyway."])

    events = run(provider)

    result = provider.received[1][0][-1]
    assert isinstance(result, ToolResultMessage)
    assert expected in result.content
    assert events[-1] == TextPiece("Sorry, let me answer anyway.")


def test_must_answer_once_the_step_limit_is_reached() -> None:
    provider = ScriptedProvider(
        [call("list_files", repo="owner/repo")],
        [call("list_files", repo="owner/repo", call_id="c2")],
        ["Final answer."],
    )

    events = run(provider, max_steps=2)

    assert [tools is None for _, tools in provider.received] == [False, False, True]
    last_sent, _ = provider.received[-1]
    assert "can't use tools any more" in last_sent[-1].content  # told to answer
    assert events[-1] == TextPiece("Final answer.")


def test_stops_when_the_daily_allowance_runs_out() -> None:
    provider = ScriptedProvider(
        [call("list_files", repo="owner/repo")],
        ["never reached"],
    )

    with pytest.raises(AllowanceUsedUp):
        run(provider, allowance=0)
    assert len(provider.received) == 1


def test_a_tool_call_the_provider_rejects_is_explained_to_the_ai() -> None:
    provider = ScriptedProvider(
        LLMToolCallError("missing properties: 'repo'"),
        [call("list_files", repo="owner/repo")],
        ["Found it."],
    )

    events = run(provider)

    note = provider.received[1][0][-1]
    assert note.role == "user" and "missing properties: 'repo'" in note.content
    assert events[-1] == TextPiece("Found it.")


def test_old_long_tool_results_are_trimmed_before_sending() -> None:
    reads = [
        [
            call(
                "read_file",
                call_id=f"c{n}",
                repo="owner/repo",
                path="README.md",
                start_line=1 + 80 * n,
            )
        ]
        for n in range(3)
    ]
    provider = ScriptedProvider(
        *reads,
        [call("read_file", call_id="bad", repo="owner/repo", path="x")],
        ["Done."],
    )

    run(provider)

    sent, _ = provider.received[-1]
    results = [m.content for m in sent if isinstance(m, ToolResultMessage)]
    assert results[0] == TRIMMED  # oldest long read: replaced by a note
    assert results[1] == TRIMMED
    assert results[2].startswith("owner/repo/README.md, lines 161-240")  # newest 2
    assert results[3].startswith("Error: Not found")  # (short ones are kept anyway)


def test_waits_several_times_if_the_ai_stays_busy() -> None:
    busy = LLMRateLimitError("busy", retry_after=0.01)
    provider = ScriptedProvider(busy, busy, busy, ["Done."])

    events = run(provider)

    assert sum(isinstance(e, Step) for e in events) == 3
    assert events[-1] == TextPiece("Done.")


def test_gives_up_after_three_waits() -> None:
    busy = LLMRateLimitError("busy", retry_after=0.01)

    with pytest.raises(LLMRateLimitError):
        run(ScriptedProvider(busy, busy, busy, busy, ["never reached"]))


def test_repeating_the_same_call_gets_a_reminder() -> None:
    read = '{"repo": "owner/repo", "path": "README.md"}'
    same_read_reordered = '{"path": "README.md",  "repo": "owner/repo"}'
    provider = ScriptedProvider(
        [ToolCall(id="c1", name="read_file", arguments=read)],
        [ToolCall(id="c2", name="read_file", arguments=same_read_reordered)],
        [
            call(
                "read_file",
                call_id="c3",
                repo="owner/repo",
                path="README.md",
                start_line=81,
            )
        ],
        ["Done."],
    )

    run(provider)

    sent, _ = provider.received[-1]
    results = [m.content for m in sent if isinstance(m, ToolResultMessage)]
    assert not results[0].endswith(REPEATED)  # (trimmed by now, anyway)
    assert results[1].endswith(REPEATED)  # same call again: reminded
    assert not results[2].endswith(REPEATED)  # a new part: no reminder


def test_waits_and_retries_when_the_ai_is_busy() -> None:
    provider = ScriptedProvider(
        LLMRateLimitError("busy", retry_after=0.01),
        ["Done."],
    )

    events = run(provider)

    assert isinstance(events[0], Step) and "waiting" in events[0].label
    assert events[-1] == TextPiece("Done.")


def test_long_waits_are_not_attempted() -> None:
    provider = ScriptedProvider(LLMRateLimitError("daily limit", retry_after=3600))

    with pytest.raises(LLMRateLimitError):
        run(provider)


def test_grep_file_cites_each_group_of_matching_lines() -> None:
    provider = ScriptedProvider(
        [call("grep_file", repo="owner/repo", path="src/app.py", text="tarlette")],
        ["Answer."],
    )

    events = run(provider)

    assert Step("🔍 Finding “tarlette” in owner/repo/src/app.py") in events
    cites = [e.source for e in events if isinstance(e, Cite)]
    assert cites == [
        Source(repo="owner/repo", path="src/app.py", start_line=1, end_line=5),
        Source(repo="owner/repo", path="src/app.py", start_line=16, end_line=16),
    ]
    result = provider.received[1][0][-1]
    assert isinstance(result, ToolResultMessage)
    assert "16: from Starlette.legacy import old" in result.content


def test_grep_file_scattered_over_a_file_is_not_cited() -> None:
    # "5" is in lines 5, 15, 25, 35, 45, 50-59, 65, ...: many separate groups.
    provider = ScriptedProvider(
        [call("grep_file", repo="owner/repo", path="README.md", text="5")],
        ["Answer."],
    )

    events = run(provider)

    assert not [e for e in events if isinstance(e, Cite)]
    result = provider.received[1][0][-1]
    assert isinstance(result, ToolResultMessage)
    assert "15: line 15" in result.content  # the AI still sees the lines
