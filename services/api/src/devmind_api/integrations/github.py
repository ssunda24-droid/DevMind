"""Reads public GitHub repositories: list a folder, read a file, find lines in
a file, search code.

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
# Each read is kept small: it is sent to the AI again on later steps, and
# Groq's free plan allows only 8,000 tokens a minute.
LINES_PER_READ = 80  # file lines per read_file call
MAX_CHARS = 4_000
# Search results are kept short: the AI is sent them again on every later step.
SEARCH_RESULTS = 5  # files shown per search
SNIPPET_CHARS = 200  # one matching snippet per file, cut to this length
# grep_file: matching lines shown, each cut to LINE_CHARS; nearby matches
# (at most GROUP_GAP lines apart) are cited as one range.
MAX_MATCHES = 40
LINE_CHARS = 200
GROUP_GAP = 3
# Search qualifiers that would widen a search beyond the asked repository.
SCOPE_QUALIFIER = re.compile(r"\b(?:repo|org|user):\S*", re.IGNORECASE)


@dataclass(frozen=True)
class FilePart:
    """Some lines of a file: the text for the AI, and which lines they were."""

    text: str
    repo: str
    path: str
    first_line: int
    last_line: int


@dataclass(frozen=True)
class FileMatches:
    """Lines of a file that contain some text: the text for the AI, and the
    ranges of lines it showed (nearby matches grouped), to cite."""

    text: str
    repo: str
    path: str
    ranges: list[tuple[int, int]]


class GitHubError(Exception):
    """Something to tell the AI in plain words, e.g. "Not found"."""


def clean_path(path: str) -> str:
    path = path.strip().strip("/")
    if ".." in path.split("/") or "\\" in path or len(path) > 500:
        raise GitHubError(f"'{path}' is not a valid path inside a repository.")
    return path


def find_line(lines: list[str], find: str, path: str) -> int:
    """Where to start reading to show the first line containing `find`
    (exact case first, then any case): a few lines before it, for context."""
    for match in (lambda line: find in line, lambda line: find.lower() in line.lower()):
        for number, line in enumerate(lines, start=1):
            if match(line):
                return max(1, number - 5)
    raise GitHubError(f"'{find}' does not appear in '{path}'.")


def group_lines(numbers: list[int]) -> list[tuple[int, int]]:
    """[110, 111, 113, 300] -> [(110, 113), (300, 300)]: line numbers at most
    GROUP_GAP apart become one range."""
    ranges: list[tuple[int, int]] = []
    for number in numbers:
        if ranges and number - ranges[-1][1] <= GROUP_GAP:
            ranges[-1] = (ranges[-1][0], number)
        else:
            ranges.append((number, number))
    return ranges


def check_repo(repo: str) -> None:
    if not REPO_NAME.match(repo):
        raise GitHubError(
            f"'{repo}' is not a repository name. Use the form owner/name, "
            "e.g. fastapi/fastapi."
        )


class GitHubClient:
    def __init__(
        self,
        token: str | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._token = token
        self._transport = transport  # tests pass a fake GitHub here

    async def _send(
        self, url: str, accept: str, params: dict[str, str | int] | None = None
    ) -> httpx2.Response:
        """GET from GitHub. Raises GitHubError if GitHub can't be reached or
        its limit is reached; other errors are left to the caller."""
        headers = {
            "Accept": accept,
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
                response = await client.get(url, headers=headers, params=params)
        except httpx2.HTTPError as error:
            raise GitHubError("Could not reach GitHub. Try again later.") from error

        if response.status_code == 429 or (
            response.status_code == 403
            and response.headers.get("x-ratelimit-remaining") == "0"
        ):
            raise GitHubError(
                "GitHub's limit has been reached for now (searches: about 10 "
                "a minute). Try again in a while, or use list_files and read_file."
            )
        return response

    async def _get(self, repo: str, path: str, raw: bool) -> httpx2.Response:
        check_repo(repo)
        response = await self._send(
            f"{GITHUB_API}/repos/{repo}/contents/{quote(path)}",
            # raw = the file's text itself, instead of JSON describing it
            "application/vnd.github.raw+json" if raw else "application/vnd.github+json",
        )
        if response.status_code == 404:
            raise GitHubError(
                f"Not found: '{path or '(top level)'}' in {repo}. Check the "
                "repository name and path; they are case-sensitive, and only "
                "public repositories can be read."
            )
        if response.status_code != 200:
            raise GitHubError(f"GitHub returned an error ({response.status_code}).")
        return response

    async def search_code(self, repo: str, query: str) -> str:
        """Files in `repo` that contain the words in `query`, with snippets.
        GitHub only allows this with a token."""
        check_repo(repo)
        words = " ".join(SCOPE_QUALIFIER.sub(" ", query).split())
        if not words:
            raise GitHubError("Give some words to search for.")
        response = await self._send(
            f"{GITHUB_API}/search/code",
            # text-match: also send the snippets of code that matched
            "application/vnd.github.text-match+json",
            {"q": f"{words} repo:{repo}", "per_page": SEARCH_RESULTS},
        )
        if response.status_code == 401:
            raise GitHubError("Code search needs a GitHub token, which isn't set.")
        if response.status_code == 422:
            raise GitHubError(
                f"GitHub couldn't search {repo} for '{words}'. Check the "
                "repository name, or try simpler words."
            )
        if response.status_code != 200:
            raise GitHubError(f"GitHub returned an error ({response.status_code}).")

        found = response.json()
        items = found.get("items", [])
        if not items:
            return f"No files in {repo} contain '{words}'."
        total = found.get("total_count", len(items))
        files = "1 file" if total == 1 else f"{total} files"
        heading = (
            f"Found '{words}' in {files} of {repo} "
            f"(showing {len(items)}; use read_file to see the code):"
        )
        lines = [heading]
        for item in items:
            lines.append(item["path"])
            snippets = [
                m["fragment"]
                for m in item.get("text_matches", [])
                if m.get("property") == "content"
            ]
            for snippet in snippets[:1]:
                short = " ".join(snippet.split())  # one line
                if len(short) > SNIPPET_CHARS:
                    short = short[: SNIPPET_CHARS - 1] + "…"
                lines.append(f"  … {short}")
        if found.get("incomplete_results"):
            lines.append("(GitHub stopped early; there may be more matches.)")
        return "\n".join(lines)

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

    async def _lines(self, repo: str, path: str) -> tuple[str, list[str]]:
        """Download a text file: its cleaned path and its lines."""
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
        return path, text.splitlines()

    async def read_file(
        self, repo: str, path: str, start_line: int = 1, find: str | None = None
    ) -> FilePart:
        """Read LINES_PER_READ lines from `start_line`, or, if `find` is given,
        from a few lines before the first line that contains it."""
        path, lines = await self._lines(repo, path)
        if find:
            start_line = find_line(lines, find, path)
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

    async def grep_file(self, repo: str, path: str, text: str) -> FileMatches:
        """Every line of a file that contains `text` (exact case; if none do,
        any case), with line numbers: like `grep -n`."""
        if not text.strip():
            raise GitHubError("Give some text to look for.")
        path, lines = await self._lines(repo, path)
        numbers = [n for n, line in enumerate(lines, start=1) if text in line]
        any_case = not numbers
        if any_case:
            numbers = [
                n
                for n, line in enumerate(lines, start=1)
                if text.lower() in line.lower()
            ]
        if not numbers:
            raise GitHubError(f"No line of '{path}' contains '{text}'.")

        shown: list[str] = []
        size = 0
        for number in numbers[:MAX_MATCHES]:
            line = lines[number - 1].strip()
            if len(line) > LINE_CHARS:
                line = line[: LINE_CHARS - 1] + "…"
            line = f"{number}: {line}"
            if size + len(line) > MAX_CHARS and shown:
                break
            shown.append(line)
            size += len(line) + 1

        count = "1 line" if len(numbers) == 1 else f"{len(numbers)} lines"
        header = f"{count} of {repo}/{path} ({len(lines)} lines) contain '{text}'" + (
            " (ignoring case)" if any_case else ""
        )
        if len(shown) < len(numbers):
            header += f"; showing the first {len(shown)}. Use longer text to narrow it"
        header += ". To see code around a line, read_file with start_line:"
        return FileMatches(
            text=header + "\n" + "\n".join(shown),
            repo=repo,
            path=path,
            ranges=group_lines(numbers[: len(shown)]),
        )
