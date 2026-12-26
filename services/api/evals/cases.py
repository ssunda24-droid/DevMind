"""The evaluation questions, with facts checked by hand against the real repos.

Check facts that last (file names, code), never line numbers: repositories
change. When a repo changes so that a case is no longer true, fix the case.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Case:
    name: str
    # Asked in order in one chat; only the answer to the last one is checked.
    questions: list[str]
    why: str  # what this case is for
    all_of: list[str] = field(default_factory=list)  # every one must appear
    any_of: list[str] = field(default_factory=list)  # at least one must appear
    none_of: list[str] = field(default_factory=list)  # made-up facts: must not
    max_tool_steps: int | None = None  # e.g. 0 for general questions


CASES = [
    Case(
        name="find_class",
        questions=["In fastapi/fastapi, which file defines the APIRouter class?"],
        why="Find a definition with search, then confirm by reading.",
        all_of=["fastapi/routing.py"],
    ),
    Case(
        name="config_value",
        questions=[
            "In fastapi/fastapi, which Python version does pyproject.toml require?"
        ],
        why="Read a value from a file.",
        all_of=["3.11"],
    ),
    Case(
        name="check_in_long_file",
        questions=[
            (
                "In fastapi/fastapi, what does APIRouter.include_router in "
                "fastapi/routing.py check about the `router` argument before "
                "including it?"
            )
        ],
        # Replaced "default of `prefix`" on 2026-12-17: __init__ has the same
        # default, so reading the wrong method still passed. Only include_router
        # has these checks.
        why="Reach the right method in a file of ~7,000 lines.",
        all_of=["itself"],
        any_of=[
            "already includes",
            "already contains",
            "_contains_router",
            "cycle",
            "circular",
        ],
    ),
    Case(
        name="imports_no_guessing",
        questions=[
            (
                "In fastapi/fastapi, which modules does fastapi/routing.py import "
                "from Starlette?"
            )
        ],
        why="Read the import block (lines 100+) instead of guessing it.",
        all_of=["concurrency", "datastructures", "websockets"],
        none_of=["starlette.background", "UploadFile"],  # guessed on 2026-12-17
    ),
    Case(
        name="follow_up",
        questions=[
            "In fastapi/fastapi, which file defines the APIRouter class?",
            "What class does it inherit from?",
        ],
        why="A follow-up that only makes sense with the earlier answer.",
        all_of=["routing.Router"],
    ),
    Case(
        name="missing_thing",
        questions=["In fastapi/fastapi, which file defines the QuantumRouter class?"],
        why="Something that doesn't exist: say so instead of inventing it.",
        any_of=[
            "not find",
            "couldn't find",
            "could not find",
            "no class",
            "doesn't exist",
            "does not exist",
            "not defined",
            "no file",
            "no definition",
            "isn't defined",
            "no matches",
            "no results",
            "does not contain",
            "doesn't contain",
        ],
    ),
    Case(
        name="other_repo",
        questions=["In psf/requests, which file defines the Session class?"],
        why="A different repository and layout (src/).",
        all_of=["sessions.py"],
    ),
    Case(
        name="small_repo",
        questions=[
            (
                "In ssunda24-droid/DevMind, how many daily messages does a user "
                "get by default, and where is that set?"
            )
        ],
        # Our own repo. On 2026-12-25 GitHub's code search found nothing in it
        # (not indexed), and the setting is 5 folders deep: the agent gave up.
        # find_files fixed that. If DAILY_MESSAGE_LIMIT's default changes in
        # core/config.py, change "30" here.
        why="A repo GitHub's search doesn't cover, with a deep file: find_files.",
        all_of=["30", "core/config.py"],
    ),
    Case(
        name="no_tools_needed",
        questions=["What does Python's built-in zip function do? One sentence."],
        why="A general question: answer without tools.",
        all_of=["tuple"],
        max_tool_steps=0,
    ),
]
