"""Test helpers: a scripted AI and a pretend GitHub."""

import json
from collections.abc import AsyncIterator

import httpx2

from devmind_api.integrations.llm.base import Message, ToolCall, ToolSpec


def call(name: str, call_id: str = "c1", **arguments: object) -> ToolCall:
    return ToolCall(id=call_id, name=name, arguments=json.dumps(arguments))


class ScriptedProvider:
    """An AI that follows a script: each item is what it "says" on one turn,
    a list of text pieces and/or ToolCalls (or an exception to raise).
    It records what it was sent, so tests can check the conversation."""

    def __init__(self, *turns: list[str | ToolCall] | Exception) -> None:
        self.turns = list(turns)
        self.received: list[tuple[list[Message], list[ToolSpec] | None]] = []

    async def stream_reply(
        self,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> AsyncIterator[str | ToolCall]:
        self.received.append((list(messages), tools))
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
}


def fake_github(requests: list[httpx2.Request] | None = None) -> httpx2.MockTransport:
    """Serves owner/repo with the FILES above; everything else is 404."""

    def handler(request: httpx2.Request) -> httpx2.Response:
        if requests is not None:
            requests.append(request)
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
