"""The tools the agent can use, described so the AI knows when to use them."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends
from pydantic import BaseModel, Field

from devmind_api.agents.sources import Source
from devmind_api.core.config import Settings, get_settings
from devmind_api.integrations.github import GitHubClient, GitHubError
from devmind_api.integrations.llm.base import ToolSpec

# grep_file's matches are cited only if they fall in this many groups or
# fewer; matches scattered over a file (e.g. a common word) would bury the
# list of sources under one-line entries.
MAX_CITED_GROUPS = 5

REPO = Field(description='Repository as "owner/name", e.g. "fastapi/fastapi"')


class ListFilesInput(BaseModel):
    repo: str = REPO
    path: str = Field(default="", description="Folder to list; empty for the top")


class FindFilesInput(BaseModel):
    repo: str = REPO
    name: str = Field(
        min_length=1,
        max_length=100,
        description='Part of a file name or path, e.g. "config", "routing.py" '
        'or "api/routes"; any case',
    )


class SearchCodeInput(BaseModel):
    repo: str = REPO
    query: str = Field(
        min_length=1,
        max_length=200,
        description='Words to find, e.g. "use_one_message" or "class Settings"',
    )


class ReadFileInput(BaseModel):
    repo: str = REPO
    path: str = Field(description='File to read, e.g. "README.md"')
    start_line: int = Field(
        default=1, ge=1, description="Line to start at; files are read in parts"
    )
    find: str | None = Field(
        default=None,
        max_length=200,
        description='Optional: text to jump to, e.g. "def include_router". '
        "Reading starts just before its first appearance; use it instead of "
        "paging through a long file. On a Python def or class with long "
        "parameter docs or docstring, those are summarized and the code shown.",
    )


class GrepFileInput(BaseModel):
    repo: str = REPO
    path: str = Field(description='File to look in, e.g. "fastapi/routing.py"')
    text: str = Field(
        min_length=1,
        max_length=200,
        description='Text the lines must contain, e.g. "from starlette" or "def "',
    )


@dataclass(frozen=True)
class ToolResult:
    text: str  # what the AI is given
    sources: tuple[Source, ...] = ()  # what the tool showed, to cite


@dataclass(frozen=True)
class Tool:
    name: str
    description: str  # the AI reads this to decide when to use the tool
    input_model: type[BaseModel]  # checks the AI's inputs; becomes the schema
    run: Callable[[Any], Awaitable[ToolResult]]
    label: Callable[[Any], str]  # what the person sees, e.g. "📄 Reading ..."

    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.name,
            description=self.description,
            parameters=self.input_model.model_json_schema(),
        )


def github_tools(client: GitHubClient, can_search: bool = False) -> list[Tool]:
    """The GitHub tools. search_code is only offered when `can_search` (GitHub
    requires a token for it): a tool that always fails would waste the AI's steps.
    """

    async def list_files(args: ListFilesInput) -> ToolResult:
        try:
            return ToolResult(await client.list_files(args.repo, args.path))
        except GitHubError as error:
            return ToolResult(f"Error: {error}")

    async def find_files(args: FindFilesInput) -> ToolResult:
        try:
            return ToolResult(await client.find_files(args.repo, args.name))
        except GitHubError as error:
            return ToolResult(f"Error: {error}")

    async def search_code(args: SearchCodeInput) -> ToolResult:
        try:
            return ToolResult(await client.search_code(args.repo, args.query))
        except GitHubError as error:
            return ToolResult(f"Error: {error}")

    async def read_file(args: ReadFileInput) -> ToolResult:
        try:
            part = await client.read_file(
                args.repo, args.path, args.start_line, args.find
            )
        except GitHubError as error:
            return ToolResult(f"Error: {error}")
        if part.last_line < part.first_line:
            return ToolResult(part.text)  # an empty file: nothing to cite
        source = Source(
            repo=part.repo,
            path=part.path,
            start_line=part.first_line,
            end_line=part.last_line,
        )
        return ToolResult(part.text, (source,))

    async def grep_file(args: GrepFileInput) -> ToolResult:
        try:
            found = await client.grep_file(args.repo, args.path, args.text)
        except GitHubError as error:
            return ToolResult(f"Error: {error}")
        if len(found.ranges) > MAX_CITED_GROUPS:
            return ToolResult(found.text)  # scattered matches: a map, not reading
        sources = tuple(
            Source(repo=found.repo, path=found.path, start_line=a, end_line=b)
            for a, b in found.ranges
        )
        return ToolResult(found.text, sources)

    tools = [
        Tool(
            name="list_files",
            description="List the files and folders in a folder of a public "
            "GitHub repository. Start here to learn a repository's layout.",
            input_model=ListFilesInput,
            run=list_files,
            label=lambda a: f"📂 Listing {a.repo}/{a.path}".rstrip("/"),
        ),
        Tool(
            name="find_files",
            description="Find files anywhere in a public GitHub repository "
            "whose path contains some text (a file or folder name), in one "
            "step, however deep they are. Use it to go straight to a file, "
            "e.g. find the settings with 'config' or 'settings', instead of "
            "listing folder after folder. Works on every repository.",
            input_model=FindFilesInput,
            run=find_files,
            label=lambda a: f"🗂️ Finding files named “{a.name}” in {a.repo}",
        ),
        Tool(
            name="read_file",
            description="Read a text file from a public GitHub repository, "
            "80 lines at a time, with line numbers. To see a function or class "
            "in a long file, pass its name as `find`.",
            input_model=ReadFileInput,
            run=read_file,
            label=lambda a: (
                f"📄 Reading {a.repo}/{a.path}"
                + (
                    f" at “{a.find}”"
                    if a.find
                    else f" from line {a.start_line}"
                    if a.start_line > 1
                    else ""
                )
            ),
        ),
        Tool(
            name="grep_file",
            description="Show every line of one file that contains some text, "
            "with line numbers (like grep -n). Use it to collect all the places "
            "something appears in a long file, e.g. every import from a package "
            "or every function definition, in one step instead of reading page "
            "by page.",
            input_model=GrepFileInput,
            run=grep_file,
            label=lambda a: f"🔍 Finding “{a.text}” in {a.repo}/{a.path}",
        ),
    ]
    if can_search:
        tools.append(
            Tool(
                name="search_code",
                description="Find which files in a public GitHub repository "
                "contain some words (e.g. a function or class name), with short "
                "snippets. Faster than browsing folders when you know a name. "
                "Searches whole words in the default branch; punctuation is "
                "ignored. Then read_file the files you need.",
                input_model=SearchCodeInput,
                run=search_code,
                label=lambda a: f"🔎 Searching {a.repo} for “{a.query}”",
            )
        )
    return tools


def get_tools(settings: Annotated[Settings, Depends(get_settings)]) -> list[Tool]:
    token = settings.github_token.get_secret_value() if settings.github_token else None
    return github_tools(GitHubClient(token=token), can_search=token is not None)
