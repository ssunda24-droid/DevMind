"""The agent loop: ask the AI, run the tools it asks for, repeat until it answers.

    1. Send the conversation and the tool "menu" to the AI.
    2. If it answers: done.
    3. If it asks for tools: run them, add the results to the conversation, go to 1.

The AI never runs anything itself; it only asks, and this code decides.
"""

import asyncio
import math
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass

from pydantic import ValidationError

from devmind_api.agents.sources import Source
from devmind_api.agents.tools import Tool, ToolResult
from devmind_api.integrations.llm.base import (
    ChatMessage,
    LLMError,
    LLMProvider,
    LLMRateLimitError,
    LLMToolCallError,
    Message,
    ToolCall,
    ToolCallsMessage,
    ToolResultMessage,
)

# Waits longer than this (e.g. the daily limit) aren't worth waiting for.
# Groq's free plan allows 8,000 tokens a minute, and every AI call re-sends the
# whole conversation, so agent runs often need to wait for the next minute.
MAX_WAIT_SECONDS = 60


@dataclass
class TextPiece:
    text: str


@dataclass
class Step:
    label: str  # shown to the person, e.g. "📄 Reading fastapi/fastapi/README.md"


@dataclass
class Cite:
    source: Source  # part of a file the agent read (not shown live)


AgentEvent = TextPiece | Step | Cite


class AllowanceUsedUp(Exception):
    """The person's daily messages ran out partway through the agent's work."""


async def run_agent(
    provider: LLMProvider,
    system_prompt: str,
    history: list[Message],
    tools: list[Tool],
    max_steps: int,
    allow_ai_call: Callable[[], Awaitable[bool]],
) -> AsyncIterator[AgentEvent]:
    """Yield the answer's text, the agent's steps and what it read, as they happen.

    `allow_ai_call` is awaited before each AI call after the first (the caller
    already counted the first one); if it returns False, AllowanceUsedUp is raised.
    """
    messages: list[Message] = list(history)
    tools_by_name = {tool.name: tool for tool in tools}
    said_something = False

    for step in range(max_steps + 1):
        if step > 0 and not await allow_ai_call():
            raise AllowanceUsedUp()
        # On the last step, offer no tools: the AI must answer with what it has.
        menu = [tool.spec() for tool in tools] if step < max_steps else None

        text = ""
        calls: list[ToolCall] = []
        rejected: LLMToolCallError | None = None
        for attempt in (1, 2):
            try:
                async for item in provider.stream_reply(system_prompt, messages, menu):
                    if isinstance(item, ToolCall):
                        calls.append(item)
                        continue
                    if not text and said_something:
                        yield TextPiece("\n\n")  # space after earlier text
                    text += item
                    yield TextPiece(item)
                break
            except LLMToolCallError as error:
                rejected = error  # handled below, like a tool that failed
                break
            except LLMRateLimitError as error:
                # Too many tokens this minute: wait as asked, then retry once.
                wait = error.retry_after
                if attempt == 2 or text or calls or wait is None:
                    raise
                if wait > MAX_WAIT_SECONDS:
                    raise
                yield Step(f"⏳ The AI is busy; waiting {math.ceil(wait)} seconds…")
                await asyncio.sleep(wait)
        said_something = said_something or bool(text)

        if rejected:
            # The provider refused the AI's tool call (e.g. a missing input).
            # Tell the AI why and let it try again; this uses a step.
            if text:
                messages.append(ChatMessage(role="assistant", content=text))
            messages.append(
                ChatMessage(
                    role="user",
                    content=f"(Note from DevMind, not the user: your tool call "
                    f"was rejected: {rejected}. Call the tool again with valid "
                    "inputs, or answer without it.)",
                )
            )
            continue

        if not calls:
            return  # the AI answered: done

        messages.append(ToolCallsMessage(content=text, tool_calls=calls))
        for call in calls:
            label, result = await run_tool(tools_by_name, call)
            if label:
                yield Step(label)
            if result.source:
                yield Cite(result.source)
            messages.append(
                ToolResultMessage(tool_call_id=call.id, content=result.text)
            )

    raise LLMError("The AI kept asking for tools and never answered")


async def run_tool(
    tools: dict[str, Tool], call: ToolCall
) -> tuple[str | None, ToolResult]:
    """Run one tool call. Returns (label for the person, result for the AI).

    Mistakes by the AI (unknown tool, bad inputs) become an error result, so it
    can correct itself instead of the whole answer failing.
    """
    tool = tools.get(call.name)
    if tool is None:
        return None, ToolResult(f"Error: there is no tool called '{call.name}'.")
    try:
        args = tool.input_model.model_validate_json(call.arguments or "{}")
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}"
            for e in error.errors()
        )
        return None, ToolResult(f"Error: invalid inputs for {call.name}: {problems}")
    return tool.label(args), await tool.run(args)
