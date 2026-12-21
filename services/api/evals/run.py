"""Run the evaluation set against the real AI and GitHub, and score the answers.

    uv run python -m evals.run                    # all cases
    uv run python -m evals.run --only follow_up   # just some (saves quota)

Uses the whole app (agent, tools, follow-up memory, sources) with your .env
settings, but a temporary database and a pretend signed-in user. Each case
costs a few Groq requests: the free plan allows 100 a day, so don't run it
in CI. Results are saved in evals/results/ (git-ignored) to compare runs.
"""

import argparse
import json
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from devmind_api.core.auth import get_current_user
from devmind_api.core.config import Settings
from devmind_api.integrations.auth.base import CurrentUser
from devmind_api.main import create_app
from evals.cases import CASES, Case

RESULTS = Path(__file__).parent / "results"
WAITING = "⏳"  # steps that are waits for Groq, not tool use


def normalize(text: str) -> str:
    # Markdown backticks and letter case shouldn't decide a match.
    return text.replace("`", "").lower()


def check(case: Case, answer: str, tool_steps: int) -> list[str]:
    """What's wrong with the answer; an empty list means it passed."""
    text = normalize(answer)
    problems = [f"missing: {f}" for f in case.all_of if normalize(f) not in text]
    if case.any_of and not any(normalize(f) in text for f in case.any_of):
        problems.append(f"missing one of: {', '.join(case.any_of)}")
    problems += [f"made up: {f}" for f in case.none_of if normalize(f) in text]
    if case.max_tool_steps is not None and tool_steps > case.max_tool_steps:
        problems.append(f"used {tool_steps} tool steps (max {case.max_tool_steps})")
    return problems


def run_case(client: TestClient, case: Case) -> dict[str, Any]:
    started = time.monotonic()
    used_before = client.get("/usage").json()["used"]
    conversation_id = None
    events: list[dict[str, Any]] = []
    error = None
    for question in case.questions:
        response = client.post(
            "/chat", json={"conversation_id": conversation_id, "content": question}
        )
        if response.status_code != 200:
            error = f"{response.status_code}: {response.json().get('detail')}"
            break
        events = [json.loads(line) for line in response.text.splitlines() if line]
        if events[-1]["type"] == "error":
            error = events[-1]["message"]
            break
        conversation_id = events[-1]["conversation_id"]

    # Everything below describes the last question's answer, except AI calls
    # and time, which cover the whole case.
    answer = "".join(e["text"] for e in events if e["type"] == "text")
    steps = [e["label"] for e in events if e["type"] == "step"]
    tool_steps = [s for s in steps if not s.startswith(WAITING)]
    problems = [f"error: {error}"] if error else check(case, answer, len(tool_steps))
    done = events[-1] if events and events[-1]["type"] == "done" else {}
    return {
        "name": case.name,
        "passed": not problems,
        "problems": problems,
        "answer": answer,
        "steps": steps,
        "tool_steps": len(tool_steps),
        "waits": len(steps) - len(tool_steps),
        "ai_calls": client.get("/usage").json()["used"] - used_before,
        "seconds": round(time.monotonic() - started),
        "files_read": [
            f"{s['repo']}/{s['path']} {s['start_line']}-{s['end_line']}"
            for s in done.get("sources", [])
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--only", nargs="+", help="names of the cases to run")
    parser.add_argument(
        "--pause",
        type=int,
        default=20,
        help="seconds between cases, so Groq's per-minute allowance can refill",
    )
    parser.add_argument(
        "--reasoning",
        choices=["low", "medium", "high"],
        help="how much the AI thinks (default: GROQ_REASONING_EFFORT in .env)",
    )
    args = parser.parse_args()

    cases = [c for c in CASES if not args.only or c.name in args.only]
    unknown = set(args.only or []) - {c.name for c in CASES}
    if unknown:
        parser.error(f"no such case: {', '.join(sorted(unknown))}")

    with tempfile.TemporaryDirectory() as folder:
        settings = Settings(  # everything else comes from .env
            database_url=f"sqlite+aiosqlite:///{folder}/eval.db",
            daily_message_limit=10_000,  # our own allowance shouldn't interfere
            **({"groq_reasoning_effort": args.reasoning} if args.reasoning else {}),
        )
        if settings.llm_provider != "groq":
            parser.error("evals need the real AI: set LLM_PROVIDER=groq in .env")
        app = create_app(settings)
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            id="eval", email=None, name=None
        )

        print(
            f"Running {len(cases)} cases with {settings.groq_model}, reasoning "
            f"{settings.groq_reasoning_effort} "
            f"(about {4 * len(cases)} Groq requests)\n"
        )
        results = []
        with TestClient(app) as client:
            for number, case in enumerate(cases):
                if number:
                    time.sleep(args.pause)
                result = run_case(client, case)
                results.append(result)
                mark = "✅" if result["passed"] else "❌"
                print(
                    f"{mark} {case.name:<22} {result['tool_steps']} steps, "
                    f"{result['ai_calls']} AI calls, {result['seconds']}s"
                )
                for problem in result["problems"]:
                    print(f"     {problem}")
                if not result["passed"] and result["answer"]:
                    short = " ".join(result["answer"].split())[:300]
                    print(f"     answer: {short}")

    passed = sum(r["passed"] for r in results)
    print(
        f"\n{passed}/{len(results)} passed · "
        f"{sum(r['ai_calls'] for r in results)} AI calls · "
        f"{sum(r['tool_steps'] for r in results)} tool steps · "
        f"{sum(r['waits'] for r in results)} waits · "
        f"{sum(r['seconds'] for r in results)}s"
    )
    RESULTS.mkdir(exist_ok=True)
    saved = RESULTS / f"{datetime.now():%Y-%m-%d_%H%M%S}.json"
    saved.write_text(
        json.dumps(
            {
                "model": settings.groq_model,
                "reasoning_effort": settings.groq_reasoning_effort,
                "agent_max_steps": settings.agent_max_steps,
                "passed": passed,
                "total": len(results),
                "results": results,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    print(f"Details: {saved}")


if __name__ == "__main__":
    main()
