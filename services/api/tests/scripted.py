"""Test helpers: a scripted AI and a pretend GitHub."""

import json
from collections.abc import AsyncIterator

import httpx2

from devmind_api.integrations.llm.base import Message, ToolCall, ToolSpec


def call(name: str, /, call_id: str = "c1", **arguments: object) -> ToolCall:
    # `/`: the tool's name is positional only, so a tool input that is also
    # called "name" (find_files has one) can be passed as name="...".
    return ToolCall(id=call_id, name=name, arguments=json.dumps(arguments))


class ScriptedProvider:
    """An AI that follows a script: each item is what it "says" on one turn,
    a list of text pieces and/or ToolCalls (or an exception to raise).
    It records what it was sent, so tests can check the conversation."""

    def __init__(self, *turns: list[str | ToolCall] | Exception) -> None:
        self.turns = list(turns)
        self.received: list[tuple[list[Message], list[ToolSpec] | None]] = []
        self.system_prompts: list[str] = []

    async def stream_reply(
        self,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> AsyncIterator[str | ToolCall]:
        self.received.append((list(messages), tools))
        self.system_prompts.append(system_prompt)
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        for item in turn:
            yield item


FILES = {
    "": [
        {"name": "src", "path": "src", "type": "dir", "size": 0},
        {"name": "README.md", "path": "README.md", "type": "file", "size": 120},
    ],
    "src": [{"name": "app.py", "path": "src/app.py", "type": "file", "size": 9}],
    "README.md": "\n".join(f"line {n}" for n in range(1, 401)),
    "src/app.py": "\n".join(
        [
            "from starlette import status",  # 1
            "from starlette.routing import Route",  # 2
            "import os",
            "",
            "from starlette.types import Scope",  # 5: grouped with 1-2
            *[""] * 10,
            "from Starlette.legacy import old",  # 16: only matches ignoring case
            "    x = 'a long line' " + "y" * 300,  # 17
        ]
    ),
    # For read_file's `find` on definitions with long headers.
    "src/defs.py": "\n".join(
        [
            "def short(a=1):",  # 1: a short header: shown as usual
            "    return a",
            "",
            "def long(",  # 4
            "    self,",
            *[f"    p{n}: Annotated[int, Doc('about p{n}')] = {n}," for n in range(25)],
            ") -> None:",  # 31
            '    """Docs."""',
            "    assert self is not None",  # 33: the code
            "    return None",
            "",
            "class Big(Base):",  # 36
            '    """',
            *["    Many lines of docs." for _ in range(25)],
            '    """',  # 63
            "    size = 1",  # 64
        ]
    ),
    "src/broken.py": "def long(\n" + "    x,\n" * 30 + "):\n  oops(\n",
}


def fake_github(requests: list[httpx2.Request] | None = None) -> httpx2.MockTransport:
    """Serves owner/repo with the FILES above; everything else is 404.
    Code search finds "line" in README.md, like GitHub, only with a token;
    owner/new is a repository code search doesn't cover (finds nothing)."""

    def handler(request: httpx2.Request) -> httpx2.Response:
        if requests is not None:
            requests.append(request)
        if request.url.path == "/search/code":
            return search(request)
        if request.url.path == "/repos/owner/repo/git/trees/HEAD":
            return tree()
        prefix = "/repos/owner/repo/contents/"
        if not request.url.path.startswith(prefix):
            return httpx2.Response(404)
        path = request.url.path.removeprefix(prefix)
        if path not in FILES:
            return httpx2.Response(404)
        content = FILES[path]
        if isinstance(content, list):
            return httpx2.Response(200, json=content)
        if "raw" not in request.headers["accept"]:  # like GitHub: file details
            return httpx2.Response(200, json={"type": "file", "path": path})
        return httpx2.Response(
            200, text=content, headers={"content-type": "application/vnd.github.raw"}
        )

    return httpx2.MockTransport(handler)


def tree() -> httpx2.Response:
    """The whole file list, like GitHub's git/trees/HEAD?recursive=1."""
    items = [
        {"path": path, "type": "tree"}
        if isinstance(content, list)
        else {"path": path, "type": "blob", "size": len(content)}
        for path, content in FILES.items()
        if path  # "" is the top folder itself
    ]
    return httpx2.Response(200, json={"tree": items, "truncated": False})


def search(request: httpx2.Request) -> httpx2.Response:
    if "authorization" not in request.headers:
        return httpx2.Response(401, json={"message": "Requires authentication"})
    words, _, repo = request.url.params["q"].rpartition(" repo:")
    if repo not in ("owner/repo", "owner/new"):
        return httpx2.Response(422)
    items = []
    if repo == "owner/new":
        pass  # a repository GitHub hasn't indexed: every search finds nothing
    elif words == "the":  # the index check: owner/repo is indexed
        items = [{"path": "README.md", "text_matches": []}]
    elif words == "line":
        items = [
            {
                "path": "README.md",
                "text_matches": [
                    {"property": "content", "fragment": "line 1\nline 2"},
                    {"property": "path", "fragment": "README.md"},
                ],
            }
        ]
    return httpx2.Response(
        200,
        json={"total_count": len(items), "incomplete_results": False, "items": items},
    )
