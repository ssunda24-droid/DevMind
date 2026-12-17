"""Each person only ever sees and changes their own chats."""

import json
from collections.abc import Callable

from fastapi.testclient import TestClient

from devmind_api.integrations.auth.base import CurrentUser
from tests.conftest import ALICE

BOB = CurrentUser(id="bob-uid", email="bob@example.com")
SignInAs = Callable[[CurrentUser], None]


def start_chat(client: TestClient, content: str) -> int:
    response = client.post("/chat", json={"content": content})
    return json.loads(response.text.splitlines()[-1])["conversation_id"]


def test_each_user_lists_only_their_own_chats(
    client: TestClient, sign_in_as: SignInAs
) -> None:
    alice_chat = start_chat(client, "alice's secret")
    sign_in_as(BOB)
    bob_chat = start_chat(client, "bob's chat")

    assert client.get("/conversations").json() == [
        {"id": bob_chat, "title": "bob's chat"}
    ]
    sign_in_as(ALICE)
    assert client.get("/conversations").json() == [
        {"id": alice_chat, "title": "alice's secret"}
    ]


def test_cannot_open_someone_elses_chat(
    client: TestClient, sign_in_as: SignInAs
) -> None:
    alice_chat = start_chat(client, "alice's secret")
    sign_in_as(BOB)

    response = client.get(f"/conversations/{alice_chat}")

    assert response.status_code == 404  # same as a chat that doesn't exist
    assert "secret" not in response.text


def test_cannot_delete_someone_elses_chat(
    client: TestClient, sign_in_as: SignInAs
) -> None:
    alice_chat = start_chat(client, "alice's secret")
    sign_in_as(BOB)

    assert client.delete(f"/conversations/{alice_chat}").status_code == 404

    sign_in_as(ALICE)
    assert client.get(f"/conversations/{alice_chat}").status_code == 200


def test_cannot_add_to_or_read_through_someone_elses_chat(
    client: TestClient, sign_in_as: SignInAs
) -> None:
    alice_chat = start_chat(client, "alice's secret")
    sign_in_as(BOB)

    response = client.post(
        "/chat", json={"conversation_id": alice_chat, "content": "what did she say?"}
    )

    assert response.status_code == 404
    sign_in_as(ALICE)
    assert len(client.get(f"/conversations/{alice_chat}").json()["messages"]) == 2
