"""Citations: the parts of files the agent read, shown under its answer.

They come from the tool calls our code ran, not from the AI's text, so every
source listed was really read.
"""

from urllib.parse import quote

from pydantic import BaseModel, computed_field


class Source(BaseModel):
    repo: str  # "owner/name"
    path: str
    start_line: int
    end_line: int

    @computed_field
    @property
    def url(self) -> str:
        # HEAD = the default branch as it is now. plain=1 shows the file as
        # code (not rendered Markdown), so the line link works for every file.
        return (
            f"https://github.com/{self.repo}/blob/HEAD/{quote(self.path)}"
            f"?plain=1#L{self.start_line}-L{self.end_line}"
        )


def add_source(sources: list[Source], new: Source) -> None:
    """Add `new`, joining it with an overlapping or adjoining range of the
    same file (reading lines 1-150 then 151-300 becomes one source, 1-300)."""
    for i, old in enumerate(sources):
        same_file = (old.repo, old.path) == (new.repo, new.path)
        touching = (
            new.start_line <= old.end_line + 1 and old.start_line <= new.end_line + 1
        )
        if same_file and touching:
            sources[i] = old.model_copy(
                update={
                    "start_line": min(old.start_line, new.start_line),
                    "end_line": max(old.end_line, new.end_line),
                }
            )
            # The joined range may now touch another range of the same file.
            joined = sources.pop(i)
            add_source(sources, joined)
            return
    sources.append(new)
