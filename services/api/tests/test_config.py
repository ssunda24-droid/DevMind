"""Settings: defaults, environment-variable overrides, and validation."""

import pytest
from pydantic import ValidationError

from devmind_api.core.config import Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Start every test here with none of our variables set, whatever your shell has.
    for name in (
        "APP_NAME",
        "APP_ENV",
        "CORS_ORIGINS",
        "LLM_PROVIDER",
        "GROQ_API_KEY",
        "GROQ_MODEL",
        "DATABASE_URL",
        "FIREBASE_PROJECT_ID",
    ):
        monkeypatch.delenv(name, raising=False)


def test_defaults() -> None:
    settings = Settings(_env_file=None)

    assert settings.app_name == "devmind-api"
    assert settings.app_env == "development"
    assert settings.cors_origins == ["http://localhost:3000"]
    assert settings.llm_provider == "fake"


def test_env_var_overrides_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")

    assert Settings(_env_file=None).app_env == "production"


def test_invalid_environment_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "prod")  # typo: not an allowed value

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_cors_origins_parsed_from_comma_separated_string(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "CORS_ORIGINS", "http://localhost:3000, https://devmind.example.com"
    )

    assert Settings(_env_file=None).cors_origins == [
        "http://localhost:3000",
        "https://devmind.example.com",
    ]


@pytest.mark.parametrize("key", [None, ""])
def test_groq_without_key_is_rejected(
    monkeypatch: pytest.MonkeyPatch, key: str | None
) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    if key is not None:
        monkeypatch.setenv("GROQ_API_KEY", key)

    with pytest.raises(ValidationError, match="GROQ_API_KEY"):
        Settings(_env_file=None)


def test_api_key_is_hidden_when_settings_are_printed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "super-secret")

    assert "super-secret" not in repr(Settings(_env_file=None))


@pytest.mark.parametrize(
    ("given", "used"),
    [
        # Neon: libpq options our driver doesn't know
        (
            (
                "postgresql://u:p%40ss@ep-x.neon.tech/db?sslmode=require"
                "&channel_binding=require"
            ),
            "postgresql+asyncpg://u:p%40ss@ep-x.neon.tech/db?ssl=require",
        ),
        # Render and others: the short scheme
        ("postgres://u:p@host:5432/db", "postgresql+asyncpg://u:p@host:5432/db"),
        # already for our driver, or SQLite: unchanged
        (
            "postgresql+asyncpg://u:p@host/db?ssl=require",
            "postgresql+asyncpg://u:p@host/db?ssl=require",
        ),
        ("sqlite+aiosqlite:///./devmind.db", "sqlite+aiosqlite:///./devmind.db"),
    ],
)
def test_host_database_addresses_are_translated_for_our_driver(
    given: str, used: str
) -> None:
    assert Settings(_env_file=None, database_url=given).database_url == used
