"""Alembic's entry point: connects to the database and runs migrations.

Used both by the `alembic` command and by the API at startup (db/migrate.py).
"""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from devmind_api.core.config import get_settings
from devmind_api.db import models  # noqa: F401  (registers the tables)
from devmind_api.db.database import Base

config = context.config

# Only the `alembic` command sets up logging here. When the API runs migrations,
# it must keep its own logging setup.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# What the tables *should* look like; used by `alembic revision --autogenerate`
# and `alembic check` to spot differences.
target_metadata = Base.metadata

# The API passes its database URL in; the `alembic` command reads DATABASE_URL.
database_url = config.get_main_option("sqlalchemy.url") or get_settings().database_url


def run_migrations_offline() -> None:
    """Print the SQL instead of running it (`alembic upgrade head --sql`)."""
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    # Batch mode lets SQLite make changes it can't do directly (e.g. drop a column).
    context.configure(
        connection=connection, target_metadata=target_metadata, render_as_batch=True
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    engine = create_async_engine(database_url, poolclass=pool.NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())
