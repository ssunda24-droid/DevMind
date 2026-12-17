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
    assert (first.first_line, first.last_line) == (1, 150)
    first = first.text

    assert first.splitlines()[0] == (
        "owner/repo/README.md, lines 1-150 of 400 (more: read_file with start_line=151):"
    )
    assert first.splitlines()[1] == "1: line 1"

    last = run(client().read_file("owner/repo", "README.md", start_line=301))
    assert (last.first_line, last.last_line) == (301, 400)
    last = last.text
    assert last.splitlines()[0] == "owner/repo/README.md, lines 301-400 of 400:"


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
