"""Picks which AI provider to use, based on settings."""

from typing import Annotated

from fastapi import Depends

from devmind_api.core.config import Settings, get_settings
from devmind_api.integrations.llm.base import LLMProvider
from devmind_api.integrations.llm.fake import FakeProvider
from devmind_api.integrations.llm.groq import GroqProvider


def get_llm_provider(
    settings: Annotated[Settings, Depends(get_settings)],
) -> LLMProvider:
    if settings.llm_provider == "groq":
        # Settings refuses to load without a key when the provider is "groq".
        assert settings.groq_api_key is not None
        return GroqProvider(
            api_key=settings.groq_api_key.get_secret_value(),
            model=settings.groq_model,
            reasoning_effort=settings.groq_reasoning_effort,
        )
    return FakeProvider()
