"""Everything DevMind writes to the AI, in one place.

- SYSTEM_PROMPT: the AI's standing instructions in every chat, in three
  sections (role, tools, rules). /chat adds earlier_reading_note to it.
- Notes the agent loop (loop.py) adds to the conversation while it works:
  TRIMMED, LAST_STEP, REPEATED and rejected_call_note.

Tool descriptions stay with their tools (tools.py), next to the inputs they
describe. Changing a text here changes how the AI behaves: after the tests,
run the evals too (`uv run python -m evals.run`).
"""

from devmind_api.agents.sources import Source

# --- Standing instructions -------------------------------------------------

ROLE = (
    "You are DevMind, a friendly assistant for software developers. "
    "Answer clearly and briefly. You may use Markdown (lists, `code`, code "
    "blocks), but not images."
)

TOOLS = (
    "You can explore public GitHub repositories with tools. Use them when a "
    "question is about a specific repository's code: use search_code (if you "
    "have it) to find where a name is used or defined, find_files to go "
    "straight to files by name (e.g. 'config'), or list_files to see the "
    "layout, then read only the files you need. A long file is read in parts: "
    "to see more, use the next start_line, or `find` with the text you want; "
    "to collect every line with some text (e.g. all its imports), use "
    "grep_file. "
    "The files you read are listed under your answer automatically, so don't "
    "add a list of them yourself. If a tool returns an error, adjust and try "
    "again. For general programming questions, answer directly without tools."
)

RULES = (
    "About a repository's code, only state what you saw in tool results. If "
    "you didn't find something, say so plainly; never fill gaps from memory or "
    "guess what the code probably contains."
)

SYSTEM_PROMPT = f"{ROLE}\n\n{TOOLS}\n\n{RULES}"  # one blank line between

# --- Added for follow-up questions -----------------------------------------

# At most this many earlier sources are listed for follow-up questions.
MAX_EARLIER_SOURCES = 10


def earlier_reading_note(sources: list[Source]) -> str:
    """A short note for the AI's instructions listing files read for earlier
    answers in this chat, so follow-up questions ("and its tests?") know
    where to look. Only names and lines: the AI re-reads what it needs."""
    if not sources:
        return ""
    lines = [
        f"- {s.repo}: {s.path} lines {s.start_line}-{s.end_line}"
        for s in sources[-MAX_EARLIER_SOURCES:]
    ]
    return (
        "\n\nFiles you read for earlier answers in this conversation (use them "
        "for follow-up questions; read again with `find` if you need the code):\n"
        + "\n".join(lines)
    )


# --- Notes added by the agent loop ------------------------------------------

# Replaces an old, long tool result, to keep the conversation small.
TRIMMED = (
    "(Result shown earlier, removed to save space. Call the tool again if needed.)"
)

# On the last step no tools are offered; this tells the AI why.
LAST_STEP = (
    "(Note from DevMind, not the user: you can't use tools any more. Answer now "
    "using only what you saw in tool results, and say plainly what you didn't "
    "find. Don't guess the rest.)"
)

# Added to a tool result when the AI repeats the exact same call.
REPEATED = (
    "\n\n(Note from DevMind: you already made this exact call earlier in this "
    "answer. For another part of a file, use a later start_line or `find`; if "
    "you have what you need, answer now.)"
)


def rejected_call_note(error: object) -> str:
    """When Groq rejects the AI's tool call (e.g. a missing input)."""
    return (
        f"(Note from DevMind, not the user: your tool call was rejected: "
        f"{error}. Call the tool again with valid inputs, or answer without it.)"
    )
