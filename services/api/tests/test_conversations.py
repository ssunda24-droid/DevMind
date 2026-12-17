"""Saved conversations: listing, opening, deleting, and surviving a restart."""

import json

from fastapi.testclient import TestClient

from devmind_api.core.auth import get_current_user
from devmind_api.core.config import Settings
from devmind_api.main import create_app
from tests.conftest import ALICE


def start_chat(client: TestClient, content: str) -> int:
    response = client.post("/chat", json={"content": content})
    return json.loads(response.text.splitlines()[-1])["conversation_id"]


def test_list_is_empty_at_first(client: TestClient) -> None:
    assert client.get("/conversations").json() == []


def test_most_recently_used_chat_is_listed_first(client: TestClient) -> None:
    first = start_chat(client, "first chat")
    second = start_chat(client, "second chat")
    assert [c["id"] for c in client.get("/conversations").json()] == [second, first]

    client.post("/chat", json={"content": "more", "conversation_id": first})

    assert client.get("/conversations").json() == [
        {"id": first, "title": "first chat"},
        {"id": second, "title": "second chat"},
    ]


def test_delete_removes_conversation_and_its_messages(client: TestClient) -> None:
    keep = start_chat(client, "keep me")
    remove = start_chat(client, "remove me")

    assert client.delete(f"/conversations/{remove}").status_code == 204

    assert client.get(f"/conversations/{remove}").status_code == 404
    assert [c["id"] for c in client.get("/conversations").json()] == [keep]
    assert len(client.get(f"/conversations/{keep}").json()["messages"]) == 2


def test_unknown_conversation_is_404(client: TestClient) -> None:
    assert client.get("/conversations/999").status_code == 404
    assert client.delete("/conversations/999").status_code == 404


def test_chats_survive_an_api_restart(settings: Settings) -> None:
    def signed_in_app():
        app = create_app(settings)
        app.dependency_overrides[get_current_user] = lambda: ALICE
        return app

    with TestClient(signed_in_app()) as client:
        conversation_id = start_chat(client, "remember me")

    # A brand-new app, as if the server was stopped and started again.
    with TestClient(signed_in_app()) as client:
        saved = client.get(f"/conversations/{conversation_id}").json()

    assert saved["messages"][0]["content"] == "remember me"
