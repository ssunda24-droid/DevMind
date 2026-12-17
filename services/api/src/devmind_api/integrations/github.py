"""Reads public GitHub repositories: list a folder, read a file.

Problems come back as GitHubError with a plain explanation, which the agent
passes to the AI so it can try something else.
"""

import re
from dataclasses import dataclass
from urllib.parse import quote

import httpx2

GITHUB_API = "https://api.github.com"
REPO_NAME = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")
MAX_ENTRIES = 200  # folder entries shown
LINES_PER_READ = 150  # file lines per read_file call
MAX_CHARS = 8_000  # keeps each read small: the AI re-reads it on every step


@dataclass(frozen=True)
class FilePart:
    """Some lines of a file: the text for the AI, and which lines they were."""

    text: str
    repo: str
    path: str
    first_line: int
    last_line: int


class GitHubError(Exception):
    """Something to tell the AI in plain words, e.g. "Not found"."""


def clean_path(path: str) -> str:
    path = path.strip().strip("/")
    if ".." in path.split("/") or "\\" in path or len(path) > 500:
        raise GitHubError(f"'{path}' is not a valid path inside a repository.")
    return path


class GitHubClient:
    def __init__(
        self,
        token: str | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._token = token
        self._transport = transport  # tests pass a fake GitHub here

    async def _get(self, repo: str, path: str, raw: bool) -> httpx2.Response:
        if not REPO_NAME.match(repo):
            raise GitHubError(
                f"'{repo}' is not a repository name. Use the form owner/name, "
                "e.g. fastapi/fastapi."
            )
        url = f"{GITHUB_API}/repos/{repo}/contents/{quote(path)}"
        headers = {
            # raw = the file's text itself, instead of JSON describing it
            "Accept": "application/vnd.github.raw+json"
            if raw
            else "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "DevMind",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            # follow_redirects: renamed or moved repositories send us onwards
            async with httpx2.AsyncClient(
                transport=self._transport, timeout=15, follow_redirects=True
            ) as client:
                response = await client.get(url, headers=headers)
        except httpx2.HTTPError as error:
            raise GitHubError("Could not reach GitHub. Try again later.") from error

        if response.status_code == 404:
            raise GitHubError(
                f"Not found: '{path or '(top level)'}' in {repo}. Check the "
                "repository name and path; they are case-sensitive, and only "
                "public repositories can be read."
            )
        if response.status_code == 429 or (
            response.status_code == 403
            and response.headers.get("x-ratelimit-remaining") == "0"
        ):
            raise GitHubError(
                "GitHub's limit for reading code has been reached for now. "
                "Try again in a while."
            )
        if response.status_code != 200:
            raise GitHubError(f"GitHub returned an error ({response.status_code}).")
        return response

    async def list_files(self, repo: str, path: str = "") -> str:
        path = clean_path(path)
        entries = (await self._get(repo, path, raw=False)).json()
        if not isinstance(entries, list):
            raise GitHubError(f"'{path}' is a file, not a folder. Use read_file.")

        entries.sort(key=lambda e: (e["type"] != "dir", e["path"].lower()))
        lines = [
            f"{e['path']}/"
            if e["type"] == "dir"
            else f"{e['path']} ({e['size']} bytes)"
            for e in entries[:MAX_ENTRIES]
        ]
        if len(entries) > MAX_ENTRIES:
            lines.append(f"... and {len(entries) - MAX_ENTRIES} more")
        where = f"{repo}/{path}" if path else repo
        return f"Contents of {where}:\n" + ("\n".join(lines) or "(empty)")

    async def read_file(self, repo: str, path: str, start_line: int = 1) -> FilePart:
        path = clean_path(path)
        if not path:
            raise GitHubError("Give the path of a file to read.")
        response = await self._get(repo, path, raw=True)
        # For a folder, GitHub sends a JSON listing even when we ask for raw.
        is_json = response.headers.get("content-type", "").startswith(
            "application/json"
        )
        if is_json and response.text.lstrip().startswith("["):
            raise GitHubError(f"'{path}' is a folder. Use list_files.")
        if b"\x00" in response.content[:8_000]:
            raise GitHubError(f"'{path}' is not a text file.")
        try:
            text = response.content.decode("utf-8")
        except UnicodeDecodeError as error:
            raise GitHubError(f"'{path}' is not a text file.") from error

        lines = text.splitlines()
        if start_line > max(len(lines), 1):
            raise GitHubError(f"'{path}' has only {len(lines)} lines.")
        shown: list[str] = []
        size = 0
        for number in range(
            start_line, min(len(lines), start_line + LINES_PER_READ - 1) + 1
        ):
            line = f"{number}: {lines[number - 1]}"
            if size + len(line) > MAX_CHARS and shown:
                break
            shown.append(line)
            size += len(line) + 1
        last = start_line + len(shown) - 1
        header = f"{repo}/{path}, lines {start_line}-{last} of {len(lines)}"
        if last < len(lines):
            header += f" (more: read_file with start_line={last + 1})"
        return FilePart(
            text=header + ":\n" + "\n".join(shown),
            repo=repo,
            path=path,
            first_line=start_line,
            last_line=last,  # less than first_line for an empty file
        )
