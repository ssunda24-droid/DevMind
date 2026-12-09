from importlib.metadata import version

from fastapi.testclient import TestClient


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "devmind-api",
        "version": version("devmind-api"),
        "environment": "test",
    }


def test_health_only_allows_get(client: TestClient) -> None:
    response = client.post("/health")

    assert response.status_code == 405
