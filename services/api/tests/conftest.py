"""Shared test setup. pytest loads this file automatically.

A "fixture" is a helper that prepares something a test needs. A test asks for
one just by having a parameter with the fixture's name.
"""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from devmind_api.core.auth import get_current_user
from devmind_api.core.config import Settings
from devmind_api.integrations.auth.base import CurrentUser
from devmind_api.main import create_app


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    # Fixed, known settings so tests never depend on your machine's .env file.
    return Settings(
        _env_file=None,
        app_env="test",
        cors_origins=["http://localhost:3000"],
        llm_provider="fake",  # tests must never call a real AI
        # A brand-new database file in a temporary folder for every test.
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        firebase_project_id="test-project",
    )


ALICE = CurrentUser(id="alice-uid", email="alice@example.com", name="Alice")


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    # A fake browser that calls the app directly, with no server or port needed.
    # It is signed in as Alice; tests/test_auth.py tests the real login check.
    app = create_app(settings)
    app.dependency_overrides[get_current_user] = lambda: ALICE
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def sign_in_as(client: TestClient) -> Callable[[CurrentUser], None]:
    """Switch which user the `client` fixture is signed in as."""

    def switch(user: CurrentUser) -> None:
        app = client.app
        assert isinstance(app, FastAPI)
        app.dependency_overrides[get_current_user] = lambda: user

    return switch
