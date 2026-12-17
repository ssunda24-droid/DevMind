"""Per-person daily message allowance.

Using one message is a single database statement that adds 1 to today's count
only if it is still below the limit. Because it's one step, two messages sent
at the same moment can't both slip through when only one is left.
"""

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from devmind_api.db.models import DailyUsage


def today() -> date:
    return datetime.now(UTC).date()


async def use_one_message(session: AsyncSession, user_id: str, limit: int) -> bool:
    """Count one message for this person today. False if they're at the limit."""
    # Both SQLite and PostgreSQL support "insert, or update if it exists"
    # (an "upsert"), but each spells it in its own SQL.
    insert = (
        postgresql.insert
        if session.bind.dialect.name == "postgresql"
        else sqlite.insert
    )
    statement = (
        insert(DailyUsage)
        .values(user_id=user_id, day=today(), count=1)
        .on_conflict_do_update(
            index_elements=[DailyUsage.user_id, DailyUsage.day],
            set_={"count": DailyUsage.count + 1},
            where=DailyUsage.count < limit,  # at the limit: change nothing
        )
        .returning(DailyUsage.count)
    )
    counted = (await session.execute(statement)).scalar_one_or_none()
    await session.commit()
    return counted is not None  # nothing returned = nothing changed = at limit


async def messages_used_today(session: AsyncSession, user_id: str) -> int:
    used = await session.scalar(
        select(DailyUsage.count).where(
            DailyUsage.user_id == user_id, DailyUsage.day == today()
        )
    )
    return used or 0
