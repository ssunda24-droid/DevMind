"""Application settings: the single source of configuration for the API.

Values are read from environment variables (and an optional `.env` file in the
directory the server is started from). Field names map to variable names
case-insensitively, e.g. `app_env` <- `APP_ENV`.
"""

from functools import lru_cache
from importlib.metadata import version
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import make_url

Environment = Literal["development", "test", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        # The shared .env also holds variables meant for other tools
        # (e.g. API_PORT for uvicorn); ignore them instead of failing.
        extra="ignore",
    )

    app_name: str = "devmind-api"
    # Read from pyproject.toml so the version is defined in exactly one place.
    app_version: str = version("devmind-api")
    app_env: Environment = "development"

    # Websites (browser origins) allowed to call this API.
    # In .env, write them comma-separated:
    #   CORS_ORIGINS=http://localhost:3000,https://devmind.example.com
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]

    # Which AI answers chat messages. "fake" is free and needs no key.
    llm_provider: Literal["fake", "groq"] = "fake"
    # SecretStr shows up as ********** if settings are ever printed or logged.
    groq_api_key: SecretStr | None = None
    groq_model: str = "openai/gpt-oss-120b"
    # How much the model thinks before answering (gpt-oss models only). More
    # thinking may reduce guessing, but uses more tokens and time.
    groq_reasoning_effort: Literal["low", "medium", "high"] = "low"

    # Where chats are saved. The default is a file next to where the API starts
    # (services/api/devmind.db). For PostgreSQL, paste the address your host
    # gives (postgresql://user:password@host/db?sslmode=require): it is
    # translated for our driver (see for_our_driver).
    database_url: str = "sqlite+aiosqlite:///./devmind.db"

    # Your Firebase project's id (Firebase console > Project settings). Login
    # tokens are only accepted if they were made for this project. Required.
    firebase_project_id: str | None = None

    # How many chat messages each person may send per day (resets at midnight
    # UTC). Protects the shared AI allowance from any single user.
    daily_message_limit: int = Field(default=30, ge=1)

    # The agent may use tools this many times per message before it must answer.
    agent_max_steps: int = Field(default=8, ge=1, le=20)
    # Optional. Without it GitHub allows 60 code lookups per hour; with a token
    # (github.com > Settings > Developer settings > fine-grained token, public
    # repositories read-only) it allows 5,000.
    github_token: SecretStr | None = None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_comma_separated(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("database_url")
    @classmethod
    def for_our_driver(cls, value: str) -> str:
        """Hosts (Neon, Render, ...) give postgres:// or postgresql:// addresses
        with libpq's options. Our driver is asyncpg: use it, spell sslmode as
        ssl, and drop channel_binding, which asyncpg doesn't accept."""
        if not value.startswith(("postgres://", "postgresql://")):
            return value  # SQLite, or already postgresql+asyncpg://
        url = make_url("postgresql://" + value.split("://", 1)[1])
        query = dict(url.query)
        query.pop("channel_binding", None)
        if "sslmode" in query:
            query["ssl"] = query.pop("sslmode")
        url = url.set(drivername="postgresql+asyncpg", query=query)
        return url.render_as_string(hide_password=False)

    @model_validator(mode="after")
    def require_key_for_groq(self) -> Self:
        if self.llm_provider == "groq" and not (
            self.groq_api_key and self.groq_api_key.get_secret_value()
        ):
            raise ValueError("LLM_PROVIDER=groq needs GROQ_API_KEY to be set")
        return self


@lru_cache
def get_settings() -> Settings:
    """Build settings once and reuse them for the life of the process."""
    return Settings()
