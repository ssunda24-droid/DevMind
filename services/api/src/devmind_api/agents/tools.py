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

REPO = Field(description='Repository as "owner/name", e.g. "fastapi/fastapi"')


class ListFilesInput(BaseModel):
    repo: str = REPO
    path: str = Field(default="", description="Folder to list; empty for the top")


class ReadFileInput(BaseModel):
    repo: str = REPO
    path: str = Field(description='File to read, e.g. "README.md"')
    start_line: int = Field(
        default=1, ge=1, description="Line to start at; files are read in parts"
    )


@dataclass(frozen=True)
class ToolResult:
    text: str  # what the AI is given
    source: Source | None = None  # what the tool read, to cite in the answer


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


def github_tools(client: GitHubClient) -> list[Tool]:
    async def list_files(args: ListFilesInput) -> ToolResult:
        try:
            return ToolResult(await client.list_files(args.repo, args.path))
        except GitHubError as error:
            return ToolResult(f"Error: {error}")

    async def read_file(args: ReadFileInput) -> ToolResult:
        try:
            part = await client.read_file(args.repo, args.path, args.start_line)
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
        return ToolResult(part.text, source)

    return [
        Tool(
            name="list_files",
            description="List the files and folders in a folder of a public "
            "GitHub repository. Start here to learn a repository's layout.",
            input_model=ListFilesInput,
            run=list_files,
            label=lambda a: f"📂 Listing {a.repo}/{a.path}".rstrip("/"),
        ),
        Tool(
            name="read_file",
            description="Read a text file from a public GitHub repository, "
            "150 lines at a time, with line numbers.",
            input_model=ReadFileInput,
            run=read_file,
            label=lambda a: (
                f"📄 Reading {a.repo}/{a.path}"
                + (f" from line {a.start_line}" if a.start_line > 1 else "")
            ),
        ),
    ]


def get_tools(settings: Annotated[Settings, Depends(get_settings)]) -> list[Tool]:
    token = settings.github_token.get_secret_value() if settings.github_token else None
    return github_tools(GitHubClient(token=token))
