"""Sum up the answer stats (db/stats.py): what answers cost, how they ended,
and how often a new chat starts with a question asked before (could a cache
have answered it?).

Run from services/api:  uv run python -m devmind_api.db.report [--days 7]
It reads the database in DATABASE_URL, like the API.
"""

import argparse
import asyncio
import statistics
from collections import Counter
from collections.abc import Sequence
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine

from devmind_api.core.config import get_settings
from devmind_api.db.models import AnswerStat, utc_now

MEASURES = {  # row label: column
    "AI calls": "ai_calls",
    "tool steps": "tool_steps",
    "waits": "waits",
    "seconds": "seconds",
}


def percentile_90(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * 0.9))]


def summarize(stats: Sequence[AnswerStat], days: int) -> str:
    """The report's text. `stats` must be oldest first."""
    if not stats:
        return f"No answers in the last {days} days."
    outcomes = Counter(s.outcome for s in stats)
    ended = ", ".join(f"{name} {n}" for name, n in outcomes.most_common())
    lines = [
        f"Answers in the last {days} days: {len(stats)} ({ended})",
        "",
        f"{'Per answer':<14}{'average':>9}{'median':>9}{'90%':>9}{'most':>9}",
    ]
    for label, column in MEASURES.items():
        values = [float(getattr(s, column)) for s in stats]
        lines.append(
            f"  {label:<12}{statistics.mean(values):>9.1f}"
            f"{statistics.median(values):>9.1f}{percentile_90(values):>9.1f}"
            f"{max(values):>9.1f}"
        )
    groq_requests = sum(s.ai_calls + s.waits for s in stats)
    lines += ["", f"Groq requests (AI calls + waits): {groq_requests}"]

    # Only questions that start a chat: a follow-up's meaning depends on the
    # chat before it, so the same words may need a different answer.
    firsts = [s for s in stats if not s.follow_up]
    seen: set[str] = set()
    repeats = 0
    for stat in firsts:
        repeats += stat.question_hash in seen
        seen.add(stat.question_hash)
    if firsts:
        lines.append(
            f"Repeats: {repeats} of {len(firsts)} new-chat questions "
            f"({repeats / len(firsts):.0%}) were asked before, word for word. "
            f"Follow-ups ({len(stats) - len(firsts)}) aren't counted."
        )
    models = Counter(s.model for s in stats)
    lines.append("Models: " + ", ".join(f"{m} ({n})" for m, n in models.items()))
    return "\n".join(lines)


async def load(database_url: str, days: int) -> list[AnswerStat]:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                select(AnswerStat)
                .where(AnswerStat.created_at >= utc_now() - timedelta(days=days))
                .order_by(AnswerStat.id)
            )
            return [AnswerStat(**row._mapping) for row in rows]
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=7, help="how far back (7)")
    args = parser.parse_args()
    stats = asyncio.run(load(get_settings().database_url, args.days))
    print(summarize(stats, args.days))


if __name__ == "__main__":
    main()
