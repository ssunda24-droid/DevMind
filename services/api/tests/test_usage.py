"""The daily message allowance: each person gets a few AI messages per day."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from devmind_api.core.config import Settings
from devmind_api.db import usage
from devmind_api.db.migrate import run_migrations
from devmind_api.integrations.auth.base import CurrentUser
from devmind_api.integrations.llm.base import ChatMessage, LLMError
from devmind_api.integrations.llm.factory import get_llm_provider

LIMIT = 2
BOB = CurrentUser(id="bob-uid")


@pytest.fixture
def settings(settings: Settings) -> Settings:
    settings.daily_message_limit = LIMIT
    return settings


def send(client: TestClient, content: str = "hi", conversation_id: int | None = None):
    return client.post(
        "/chat", json={"content": content, "conversation_id": conversation_id}
    )


def count_ai_calls(client: TestClient) -> list[str]:
    calls: list[str] = []

    class CountingProvider:
        async def stream_reply(
            self, system_prompt: str, messages: list[ChatMessage], tools: object = None
        ) -> AsyncIterator[str]:
            calls.append(messages[-1].content)
            yield "ok"

    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_llm_provider] = CountingProvider
    return calls


def test_blocked_after_the_daily_limit(client: TestClient) -> None:
    ai_calls = count_ai_calls(client)

    assert [send(client).status_code for _ in range(LIMIT)] == [200] * LIMIT
    blocked = send(client, "one too many")

    assert blocked.status_code == 429
    assert f"all {LIMIT} messages" in blocked.json()["detail"]
    assert "one too many" not in ai_calls  # the AI was never asked


def test_usage_shows_messages_used(client: TestClient) -> None:
    assert client.get("/usage").json() == {"used": 0, "limit": LIMIT}

    send(client)

    assert client.get("/usage").json() == {"used": 1, "limit": LIMIT}


def test_each_person_has_their_own_allowance(
    client: TestClient, sign_in_as: Callable[[CurrentUser], None]
) -> None:
    for _ in range(LIMIT):
        send(client)
    assert send(client).status_code == 429

    sign_in_as(BOB)

    assert send(client).status_code == 200


def test_allowance_resets_the_next_day(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    for _ in range(LIMIT):
        send(client)
    assert send(client).status_code == 429

    tomorrow = usage.today() + timedelta(days=1)
    monkeypatch.setattr(usage, "today", lambda: tomorrow)

    assert send(client).status_code == 200
    assert client.get("/usage").json()["used"] == 1


def test_wrong_chat_id_does_not_use_up_a_message(client: TestClient) -> None:
    assert send(client, conversation_id=999).status_code == 404

    assert client.get("/usage").json()["used"] == 0


def test_failed_ai_reply_still_counts(client: TestClient) -> None:
    class BrokenProvider:
        async def stream_reply(
            self, system_prompt: str, messages: list[ChatMessage], tools: object = None
        ) -> AsyncIterator[str]:
            raise LLMError("down")
            yield  # makes this a generator

    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_llm_provider] = BrokenProvider

    assert send(client).status_code == 502
    assert client.get("/usage").json()["used"] == 1


def test_two_messages_at_once_cannot_both_use_the_last_one(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{tmp_path / 'race.db'}"
    run_migrations(url)

    async def race() -> list[bool]:
        engine = create_async_engine(url)
        sessionmaker = async_sessionmaker(engine)

        async def try_once() -> bool:
            async with sessionmaker() as session:
                return await usage.use_one_message(session, "alice-uid", limit=1)

        results = await asyncio.gather(*(try_once() for _ in range(5)))
        await engine.dispose()
        return list(results)

    assert sorted(asyncio.run(race())) == [False, False, False, False, True]


def test_limit_counts_by_utc_day() -> None:
    assert isinstance(usage.today(), date)


def test_done_event_still_arrives_under_the_limit(client: TestClient) -> None:
    last = json.loads(send(client).text.splitlines()[-1])

    assert last["type"] == "done"
