"""Settings: defaults, environment-variable overrides, and validation."""

import pytest
from pydantic import ValidationError

from devmind_api.core.config import Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Start every test here with none of our variables set, whatever your shell has.
    for name in ("APP_NAME", "APP_ENV", "CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)


def test_defaults() -> None:
    settings = Settings(_env_file=None)

    assert settings.app_name == "devmind-api"
    assert settings.app_env == "development"
    assert settings.cors_origins == ["http://localhost:3000"]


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
