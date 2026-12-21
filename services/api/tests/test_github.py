"""The GitHub tools' client, against a pretend GitHub (no internet used)."""

import asyncio

import httpx2
import pytest

from devmind_api.integrations.github import GitHubClient, GitHubError
from tests.scripted import fake_github


def run(coroutine):
    return asyncio.run(coroutine)


def client(**kwargs) -> GitHubClient:
    return GitHubClient(transport=kwargs.pop("transport", fake_github()), **kwargs)


def test_list_files_shows_folders_first() -> None:
    listing = run(client().list_files("owner/repo"))

    assert listing.splitlines() == [
        "Contents of owner/repo:",
        "src/",
        "README.md (120 bytes)",
    ]


def test_read_file_returns_numbered_lines_in_parts() -> None:
    first = run(client().read_file("owner/repo", "README.md"))
    assert (first.first_line, first.last_line) == (1, 80)
    first = first.text

    assert first.splitlines()[0] == (
        "owner/repo/README.md, lines 1-80 of 400 (more: read_file with start_line=81):"
    )
    assert first.splitlines()[1] == "1: line 1"

    last = run(client().read_file("owner/repo", "README.md", start_line=321))
    assert (last.first_line, last.last_line) == (321, 400)
    last = last.text
    assert last.splitlines()[0] == "owner/repo/README.md, lines 321-400 of 400:"


@pytest.mark.parametrize(
    ("repo", "path"),
    [
        ("not a repo", "README.md"),
        ("owner/repo/extra", "README.md"),
        ("owner/repo", "../secrets"),
        ("owner/repo", ""),
    ],
)
def test_bad_inputs_are_refused_without_asking_github(repo: str, path: str) -> None:
    requests: list[httpx2.Request] = []

    with pytest.raises(GitHubError):
        run(client(transport=fake_github(requests)).read_file(repo, path))
    assert requests == []


def test_missing_file_explains_itself() -> None:
    with pytest.raises(GitHubError, match="Not found"):
        run(client().read_file("owner/repo", "nope.py"))


def test_reading_a_folder_or_listing_a_file_is_explained() -> None:
    with pytest.raises(GitHubError, match="is a folder"):
        run(client().read_file("owner/repo", "src"))
    with pytest.raises(GitHubError, match="is a file"):
        run(client().list_files("owner/repo", "README.md"))


def test_binary_file_is_refused() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=b"\x89PNG\x00\x00")

    with pytest.raises(GitHubError, match="not a text file"):
        run(client(transport=httpx2.MockTransport(handler)).read_file("o/r", "a.png"))


def test_github_rate_limit_is_explained() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(403, headers={"x-ratelimit-remaining": "0"})

    with pytest.raises(GitHubError, match="limit"):
        run(client(transport=httpx2.MockTransport(handler)).list_files("o/r"))


def test_moved_repository_is_followed() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.startswith("/repos/old/name/"):
            return httpx2.Response(
                301,
                headers={
                    "location": "https://api.github.com/repos/owner/repo/contents/"
                },
            )
        return fake_github().handle_request(request)

    assert "README.md" in run(
        client(transport=httpx2.MockTransport(handler)).list_files("old/name")
    )


def test_token_is_sent_when_given() -> None:
    requests: list[httpx2.Request] = []

    run(client(token="t0k", transport=fake_github(requests)).list_files("owner/repo"))

    assert requests[0].headers["Authorization"] == "Bearer t0k"


def test_search_finds_files_with_snippets() -> None:
    found = run(client(token="t0k").search_code("owner/repo", "line"))

    assert found.splitlines() == [
        (
            "Found 'line' in 1 file of owner/repo "
            "(showing 1; use read_file to see the code):"
        ),
        "README.md",
        "  … line 1 line 2",  # content snippets only, on one line
    ]


def test_search_with_no_matches_says_so() -> None:
    found = run(client(token="t0k").search_code("owner/repo", "zebra"))

    assert found == "No files in owner/repo contain 'zebra'."


def test_search_stays_inside_the_asked_repository() -> None:
    requests: list[httpx2.Request] = []
    github = client(token="t0k", transport=fake_github(requests))

    run(github.search_code("owner/repo", "line repo:other/secret ORG:big user:x"))

    assert requests[0].url.params["q"] == "line repo:owner/repo"


def test_search_needs_words() -> None:
    with pytest.raises(GitHubError, match="Give some words"):
        run(client(token="t0k").search_code("owner/repo", "repo:other/x"))


def test_search_without_a_token_is_explained() -> None:
    with pytest.raises(GitHubError, match="needs a GitHub token"):
        run(client().search_code("owner/repo", "line"))


def test_search_github_cannot_run_is_explained() -> None:
    with pytest.raises(GitHubError, match="couldn't search"):
        run(client(token="t0k").search_code("someone/else", "line"))


def test_find_jumps_to_the_first_matching_line() -> None:
    part = run(client().read_file("owner/repo", "README.md", find="line 200"))

    assert (part.first_line, part.last_line) == (195, 274)  # 5 lines of context
    assert "200: line 200" in part.text


def test_find_ignores_case_if_needed_and_explains_a_miss() -> None:
    part = run(client().read_file("owner/repo", "README.md", find="LINE 3"))
    assert part.first_line == 1  # line 3 is near the top

    with pytest.raises(GitHubError, match="'zebra' does not appear"):
        run(client().read_file("owner/repo", "README.md", find="zebra"))


def test_grep_file_shows_every_matching_line_and_groups_nearby_ones() -> None:
    found = run(client().grep_file("owner/repo", "src/app.py", "from starlette"))

    assert found.text.splitlines() == [
        (
            "3 lines of owner/repo/src/app.py (17 lines) contain 'from starlette'. "
            "To see code around a line, read_file with start_line:"
        ),
        "1: from starlette import status",
        "2: from starlette.routing import Route",
        "5: from starlette.types import Scope",
    ]
    assert found.ranges == [(1, 5)]  # 1, 2 and 5 are close: one range to cite


def test_grep_file_ignores_case_only_if_nothing_else_matches() -> None:
    found = run(client().grep_file("owner/repo", "src/app.py", "STARLETTE.LEGACY"))

    assert "(ignoring case)" in found.text
    assert found.text.splitlines()[1] == "16: from Starlette.legacy import old"
    assert found.ranges == [(16, 16)]


def test_grep_file_cuts_long_lines_and_limits_matches() -> None:
    long_line = run(client().grep_file("owner/repo", "src/app.py", "a long line"))
    assert long_line.text.splitlines()[1].endswith("…")
    assert len(long_line.text.splitlines()[1]) <= 205

    many = run(client().grep_file("owner/repo", "README.md", "line"))
    lines = many.text.splitlines()
    assert lines[0].startswith(
        "400 lines of owner/repo/README.md (400 lines) contain 'line'; "
        "showing the first 40. Use longer text to narrow it."
    )
    assert len(lines) == 41
    assert many.ranges == [(1, 40)]


def test_grep_file_explains_misses_and_bad_inputs() -> None:
    with pytest.raises(GitHubError, match="No line of 'src/app.py' contains 'zebra'"):
        run(client().grep_file("owner/repo", "src/app.py", "zebra"))
    with pytest.raises(GitHubError, match="Give some text"):
        run(client().grep_file("owner/repo", "src/app.py", "  "))
    with pytest.raises(GitHubError, match="is a folder"):
        run(client().grep_file("owner/repo", "src", "x"))


def test_find_on_a_long_python_header_summarizes_it_and_shows_the_code() -> None:
    part = run(client().read_file("owner/repo", "src/defs.py", find="def long"))

    lines = part.text.splitlines()
    assert lines[0] == "owner/repo/src/defs.py, lines 4-64 of 64:"
    assert lines[1].startswith("4: def long(self, p0=0, p1=1, ")
    assert lines[1].endswith("p24=24) -> None:   (in short: without type hints)")
    assert lines[2] == (
        "... lines 5-32: parameter details and docstring, skipped "
        "(read_file with start_line=4 to see them)"
    )
    assert lines[3] == "33:     assert self is not None"  # the code itself
    assert (part.first_line, part.last_line) == (4, 64)


def test_find_on_a_class_with_a_long_docstring_skips_the_docstring() -> None:
    part = run(client().read_file("owner/repo", "src/defs.py", find="class Big"))

    assert part.text.splitlines()[1:4] == [
        "36: class Big(Base):",
        (
            "... lines 37-63: the class docstring, skipped "
            "(read_file with start_line=36 to see them)"
        ),
        "64:     size = 1",
    ]


@pytest.mark.parametrize(
    ("path", "find", "first_shown"),
    [
        ("src/defs.py", "def short", "1: def short(a=1):"),  # short header
        ("src/defs.py", "p3:", "4: def long("),  # line 9, not a def line
        ("src/broken.py", "def long", "1: def long("),  # not valid Python
        ("README.md", "line 30", "25: line 25"),  # not Python
    ],
)
def test_find_shows_lines_as_usual_otherwise(
    path: str, find: str, first_shown: str
) -> None:
    part = run(client().read_file("owner/repo", path, find=find))

    assert part.text.splitlines()[1] == first_shown


def test_grep_file_suggests_find_for_python_definitions() -> None:
    found = run(client().grep_file("owner/repo", "src/defs.py", "long"))

    assert found.text.splitlines()[0].endswith(
        "read_file with start_line; to read a def or class, use read_file with "
        'find, e.g. find="def long" (long parameter docs are skipped):'
    )
    other = run(client().grep_file("owner/repo", "README.md", "line 1"))
    assert "find=" not in other.text  # no definitions, not Python
