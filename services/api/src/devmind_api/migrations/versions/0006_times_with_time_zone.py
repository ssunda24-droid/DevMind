"""Save times with their time zone (TIMESTAMPTZ in PostgreSQL).

Our times are UTC with a zone attached; PostgreSQL's driver refuses them in
columns without a zone, so saving a chat failed there. Existing times were
saved as UTC. SQLite stores times as text either way: only its table
definitions change.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-22 17:40:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TIME_COLUMNS = {
    "conversations": ["created_at", "updated_at"],
    "messages": ["created_at"],
    "answer_stats": ["created_at"],
}


def change_time_columns(with_zone: bool) -> None:
    for table, columns in TIME_COLUMNS.items():
        with op.batch_alter_table(table, schema=None) as batch_op:
            for column in columns:
                batch_op.alter_column(
                    column,
                    existing_type=sa.DateTime(timezone=not with_zone),
                    type_=sa.DateTime(timezone=with_zone),
                    existing_nullable=False,
                    # PostgreSQL: the saved times are UTC, say so when converting.
                    postgresql_using=f"{column} AT TIME ZONE 'UTC'",
                )


def upgrade() -> None:
    """Upgrade schema."""
    change_time_columns(with_zone=True)


def downgrade() -> None:
    """Downgrade schema."""
    change_time_columns(with_zone=False)
