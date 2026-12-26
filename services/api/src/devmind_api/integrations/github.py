"""Reads public GitHub repositories: list a folder, find files by name, read
a file, find lines in a file, search code.

Problems come back as GitHubError with a plain explanation, which the agent
passes to the AI so it can try something else.
"""

import ast
import copy
import re
from dataclasses import dataclass
from urllib.parse import quote

import httpx2

GITHUB_API = "https://api.github.com"
REPO_NAME = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")
MAX_ENTRIES = 200  # folder entries shown
MAX_FOUND_FILES = 30  # find_files: paths shown
# Each read is kept small: it is sent to the AI again on later steps, and
# Groq's free plan allows only 8,000 tokens a minute.
LINES_PER_READ = 80  # file lines per read_file call
MAX_CHARS = 4_000
# Search results are kept short: the AI is sent them again on every later step.
SEARCH_RESULTS = 5  # files shown per search
SNIPPET_CHARS = 200  # one matching snippet per file, cut to this length
# After a search finds nothing: a word every codebase contains. If even this
# is found nowhere, GitHub's search doesn't cover the repository.
INDEX_CHECK_WORD = "the"
# read_file with `find` on a Python def/class whose header (parameters and
# docstring) is longer than this: summarize the header, show the code.
LONG_HEADER = 20
SIGNATURE_CHARS = 600
# grep_file: matching lines shown, each cut to LINE_CHARS; nearby matches
# (at most GROUP_GAP lines apart) are cited as one range.
MAX_MATCHES = 40
LINE_CHARS = 200
GROUP_GAP = 3
# The start of a Python definition line, e.g. "    async def run(" -> "async def run".
DEFINITION = re.compile(r"^\s*((?:async\s+)?def\s+\w+|class\s+\w+)")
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
    """The first line containing `find` (exact case first, then any case)."""
    for match in (lambda line: find in line, lambda line: find.lower() in line.lower()):
        for number, line in enumerate(lines, start=1):
            if match(line):
                return number
    raise GitHubError(f"'{find}' does not appear in '{path}'.")


Definition = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef


@dataclass(frozen=True)
class LongHeader:
    signature: str  # one line, e.g. "def f(self, x=1) -> None:"
    code_starts: int  # the first line after the parameters and docstring
    skipped: str  # what the skipped lines hold


def long_header(lines: list[str], number: int) -> LongHeader | None:
    """If line `number` of this Python file starts a def or class whose
    parameters and docstring take more than LONG_HEADER lines, describe it.

    Uses Python's own parser (ast), which knows exactly where the body begins.
    """
    try:
        tree = ast.parse("\n".join(lines))
    except (SyntaxError, ValueError):
        return None  # not valid Python (e.g. another version): no summary
    for node in ast.walk(tree):
        if isinstance(node, Definition) and node.lineno == number:
            break
    else:
        return None
    body = node.body
    first = body[0]
    is_docstring = (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    )
    if is_docstring and len(body) > 1:
        body = body[1:]  # skip the docstring
    code_starts = body[0].lineno
    if code_starts - number <= LONG_HEADER:
        return None

    # The signature without type annotations (where FastAPI-style long
    # documentation lives), decorators or body: names and defaults remain.
    short = copy.copy(node)
    short.decorator_list = []
    short.body = [ast.Pass()]
    if not isinstance(short, ast.ClassDef):
        short.args = copy.deepcopy(node.args)
        for arg in ast.walk(short.args):
            if isinstance(arg, ast.arg):
                arg.annotation = None
    signature = " ".join(ast.unparse(short).splitlines()[0].split())
    if len(signature) > SIGNATURE_CHARS:
        signature = signature[: SIGNATURE_CHARS - 1] + "…"
    if isinstance(node, ast.ClassDef):
        return LongHeader(signature, code_starts, "the class docstring")
    return LongHeader(
        signature + "   (in short: without type hints)",
        code_starts,
        "parameter details and docstring",
    )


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


def not_indexed(repo: str) -> str:
    return (
        f"GitHub's code search doesn't cover {repo} at all (not even "
        f"'{INDEX_CHECK_WORD}' is found in it), so search_code can't help with "
        "this repository: don't use it for it again. Find files by name with "
        "find_files instead, trying words from the question and common names "
        "like 'config', 'settings', 'routes' or 'models', then grep_file or "
        "read_file them."
    )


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
        # Repositories GitHub's code search doesn't cover. One client serves
        # one answer, so this is forgotten after it.
        self._not_indexed: set[str] = set()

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

    async def _search(self, repo: str, words: str, results: int) -> dict:
        """GitHub's code search in one repository: its JSON answer."""
        response = await self._send(
            f"{GITHUB_API}/search/code",
            # text-match: also send the snippets of code that matched
            "application/vnd.github.text-match+json",
            {"q": f"{words} repo:{repo}", "per_page": results},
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
        return response.json()

    async def _is_indexed(self, repo: str) -> bool | None:
        """Does GitHub's code search cover `repo`? It doesn't index every
        repository (often new or small ones), and then every search finds
        nothing. A word every codebase has tells: found nowhere means not
        covered. None if we couldn't tell (e.g. the search limit)."""
        try:
            found = await self._search(repo, INDEX_CHECK_WORD, 1)
        except GitHubError:
            return None
        return found.get("total_count", 0) > 0

    async def search_code(self, repo: str, query: str) -> str:
        """Files in `repo` that contain the words in `query`, with snippets.
        GitHub only allows this with a token."""
        check_repo(repo)
        words = " ".join(SCOPE_QUALIFIER.sub(" ", query).split())
        if not words:
            raise GitHubError("Give some words to search for.")
        if repo in self._not_indexed:  # known: don't spend a search on it
            raise GitHubError(not_indexed(repo))

        found = await self._search(repo, words, SEARCH_RESULTS)
        items = found.get("items", [])
        if not items:
            covered = await self._is_indexed(repo)
            if covered:
                return f"No files in {repo} contain '{words}'."
            if covered is False:
                self._not_indexed.add(repo)
                return not_indexed(repo)
            return (
                f"GitHub's code search found no files in {repo} with "
                f"'{words}'. It doesn't cover every repository, so the code "
                "may still be there: find likely files by name with "
                "find_files, then check them with grep_file."
            )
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

    async def find_files(self, repo: str, name: str) -> str:
        """Files anywhere in `repo` whose path contains `name` (any case).

        One request gets the repository's whole file list (its "tree"), so
        unlike search_code it works on every repository, indexed or not.
        """
        check_repo(repo)
        # Wildcards aren't supported, but "*.py" still works as ".py".
        name = name.replace("*", "").strip().strip("/")
        if not name:
            raise GitHubError("Give part of a file name, e.g. 'config'.")
        response = await self._send(
            f"{GITHUB_API}/repos/{repo}/git/trees/HEAD",
            "application/vnd.github+json",
            {"recursive": "1"},
        )
        if response.status_code in (404, 409):  # 409: an empty repository
            raise GitHubError(
                f"Couldn't get the files of {repo}. Check the repository name; "
                "only public repositories can be read."
            )
        if response.status_code != 200:
            raise GitHubError(f"GitHub returned an error ({response.status_code}).")

        tree = response.json()
        wanted = name.lower()
        found = [
            item
            for item in tree.get("tree", [])
            if item.get("type") == "blob" and wanted in item["path"].lower()
        ]
        if not found:
            raise GitHubError(
                f"No file in {repo} has '{name}' in its path. Try a shorter or "
                "different part of the name (e.g. 'settings' instead of "
                "'config'), or browse with list_files."
            )
        # Best first: the text in the file's own name, then shorter paths.
        found.sort(
            key=lambda item: (
                wanted not in item["path"].rsplit("/", 1)[-1].lower(),
                item["path"].count("/"),
                item["path"].lower(),
            )
        )
        files = "1 file" if len(found) == 1 else f"{len(found)} files"
        heading = f"{files} in {repo} with '{name}' in the path"
        if len(found) > MAX_FOUND_FILES:
            heading += (
                f"; showing the best {MAX_FOUND_FILES}. Use a longer part of "
                "the name to narrow it"
            )
        if tree.get("truncated"):
            heading += " (GitHub sent only part of this very large repository)"
        lines = [f"{heading}. Then read_file the ones you need:"]
        for item in found[:MAX_FOUND_FILES]:
            lines.append(f"{item['path']} ({item.get('size', 0)} bytes)")
        return "\n".join(lines)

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
        from a few lines before the first line that contains it. If that line
        starts a Python def/class with a long header, summarize the header
        and show the code instead."""
        path, lines = await self._lines(repo, path)
        summary: LongHeader | None = None
        if find:
            found = find_line(lines, find, path)
            if path.endswith((".py", ".pyi")):
                summary = long_header(lines, found)
            if summary:
                start_line = summary.code_starts
            else:
                start_line = max(1, found - 5)  # a few lines before, for context
        if start_line > max(len(lines), 1):
            raise GitHubError(f"'{path}' has only {len(lines)} lines.")
        shown: list[str] = []
        # The summary's lines (below) count towards the size limit too.
        size = len(summary.signature) + 200 if summary else 0
        for number in range(
            start_line, min(len(lines), start_line + LINES_PER_READ - 1) + 1
        ):
            line = f"{number}: {lines[number - 1]}"
            if size + len(line) > MAX_CHARS and shown:
                break
            shown.append(line)
            size += len(line) + 1
        last = start_line + len(shown) - 1
        first = start_line
        if summary:
            first = found
            skipped = (
                f"... lines {found + 1}-{start_line - 1}: {summary.skipped}, "
                f"skipped (read_file with start_line={found} to see them)"
            )
            shown = [f"{found}: {summary.signature}", skipped, *shown]
        header = f"{repo}/{path}, lines {first}-{last} of {len(lines)}"
        if last < len(lines):
            header += f" (more: read_file with start_line={last + 1})"
        return FilePart(
            text=header + ":\n" + "\n".join(shown),
            repo=repo,
            path=path,
            first_line=first,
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
        verb = "contains" if len(numbers) == 1 else "contain"
        header = f"{count} of {repo}/{path} ({len(lines)} lines) {verb} '{text}'" + (
            " (ignoring case)" if any_case else ""
        )
        if len(shown) < len(numbers):
            header += f"; showing the first {len(shown)}. Use longer text to narrow it"
        header += ". To see code around a line, read_file with start_line"
        definition = next(
            (
                found.group(1)
                for number in numbers[: len(shown)]
                if (found := DEFINITION.match(lines[number - 1]))
            ),
            None,
        )
        if definition and path.endswith((".py", ".pyi")):
            # read_file's find skips a long header straight to the code; paging
            # with start_line may stop in the middle of the parameter docs.
            header += (
                f"; to read a def or class, use read_file with find, e.g. "
                f'find="{definition}" (long parameter docs are skipped)'
            )
        return FileMatches(
            text=header + ":\n" + "\n".join(shown),
            repo=repo,
            path=path,
            ranges=group_lines(numbers[: len(shown)]),
        )
