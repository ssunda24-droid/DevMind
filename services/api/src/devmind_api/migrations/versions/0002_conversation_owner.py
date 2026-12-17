"""Each conversation belongs to a user (their Firebase user id).

Conversations saved before logins existed get an empty owner, so nobody sees
them. Delete services/api/devmind.db for a fresh start if you prefer.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("conversations") as batch:
        batch.add_column(
            sa.Column(
                "owner_id", sa.String(length=128), nullable=False, server_default=""
            )
        )
        batch.create_index("ix_conversations_owner_id", ["owner_id"])


def downgrade() -> None:
    with op.batch_alter_table("conversations") as batch:
        batch.drop_index("ix_conversations_owner_id")
        batch.drop_column("owner_id")
