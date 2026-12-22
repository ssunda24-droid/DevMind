"""Database migrations: they build the right tables and keep existing chats."""

import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

from devmind_api.db.migrate import MIGRATIONS, run_migrations


def alembic_config(database_url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    config.set_main_option("sqlalchemy.url", database_url)
    return config


def test_migrations_match_the_models(database_url: str) -> None:
    run_migrations(database_url)

    # Fails if a model was changed without writing a migration for it.
    command.check(alembic_config(database_url))


def test_upgrade_keeps_existing_chats(tmp_path: Path) -> None:
    # SQLite only: this is about upgrading the local devmind.db file.
    path = tmp_path / "db.sqlite"
    url = f"sqlite+aiosqlite:///{path}"
    command.upgrade(alembic_config(url), "0001")  # a database from before logins
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO conversations (id, title, created_at, updated_at)"
            " VALUES (1, 'old chat', '2026-01-01', '2026-01-01')"
        )

    run_migrations(url)

    with sqlite3.connect(path) as db:
        rows = db.execute("SELECT title, owner_id FROM conversations").fetchall()
    assert rows == [("old chat", "")]  # kept, but owned by nobody
