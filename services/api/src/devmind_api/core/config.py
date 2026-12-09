"""Application settings: the single source of configuration for the API.

Values are read from environment variables (and an optional `.env` file in the
directory the server is started from). Field names map to variable names
case-insensitively, e.g. `app_env` <- `APP_ENV`.
"""

from functools import lru_cache
from importlib.metadata import version
from typing import Annotated, Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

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

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_comma_separated(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    """Build settings once and reuse them for the life of the process."""
    return Settings()
