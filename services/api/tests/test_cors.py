"""CORS: the trusted website may call the API from a browser; others may not."""

from fastapi.testclient import TestClient

TRUSTED = "http://localhost:3000"
UNTRUSTED = "http://evil.example"


def test_trusted_origin_is_allowed(client: TestClient) -> None:
    response = client.get("/health", headers={"Origin": TRUSTED})

    assert response.headers["access-control-allow-origin"] == TRUSTED


def test_untrusted_origin_gets_no_permission(client: TestClient) -> None:
    response = client.get("/health", headers={"Origin": UNTRUSTED})

    # The API still answers, but without the "allowed" header the browser
    # hides the answer from the page.
    assert "access-control-allow-origin" not in response.headers


def test_preflight_from_trusted_origin_succeeds(client: TestClient) -> None:
    response = client.options(
        "/health",
        headers={"Origin": TRUSTED, "Access-Control-Request-Method": "GET"},
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == TRUSTED


def test_preflight_from_untrusted_origin_is_rejected(client: TestClient) -> None:
    response = client.options(
        "/health",
        headers={"Origin": UNTRUSTED, "Access-Control-Request-Method": "GET"},
    )

    assert response.status_code == 400
