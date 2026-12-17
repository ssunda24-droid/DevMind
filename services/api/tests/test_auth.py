"""The real login check, with our own test keys standing in for Google's.

We sign test tokens with a private key we generate, and serve the matching
public key from a pretend "Google keys" URL, so no internet is needed.
"""

import asyncio
import datetime
import time
from collections.abc import Callable, Iterator

import httpx2
import jwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import FastAPI
from fastapi.testclient import TestClient

from devmind_api.core.auth import get_token_verifier
from devmind_api.core.config import Settings
from devmind_api.integrations.auth.base import (
    AuthUnavailableError,
    CurrentUser,
    InvalidTokenError,
)
from devmind_api.integrations.auth.firebase import FirebaseTokenVerifier
from devmind_api.main import create_app

PROJECT = "test-project"


def make_key_and_certificate() -> tuple[rsa.RSAPrivateKey, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
    now = datetime.datetime.now(datetime.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    pem = certificate.public_bytes(serialization.Encoding.PEM).decode()
    return key, pem


GOOGLE_KEY, GOOGLE_CERT = make_key_and_certificate()
STRANGER_KEY, _ = make_key_and_certificate()  # not published by "Google"


def make_token(
    key: rsa.RSAPrivateKey = GOOGLE_KEY,
    kid: str = "key-1",
    algorithm: str = "RS256",
    **changes: object,
) -> str:
    now = int(time.time())
    claims: dict[str, object] = {
        "iss": f"https://securetoken.google.com/{PROJECT}",
        "aud": PROJECT,
        "sub": "alice-uid",
        "iat": now - 10,
        "auth_time": now - 10,
        "exp": now + 3600,
        "email": "alice@example.com",
    }
    claims.update(changes)
    claims = {name: value for name, value in claims.items() if value is not None}
    return jwt.encode(claims, key, algorithm=algorithm, headers={"kid": kid})


def google_keys_server(requests: list[httpx2.Request]) -> httpx2.MockTransport:
    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(
            200,
            json={"key-1": GOOGLE_CERT},
            headers={"Cache-Control": "public, max-age=3600"},
        )

    return httpx2.MockTransport(handler)


def make_verifier(
    requests: list[httpx2.Request] | None = None,
) -> FirebaseTokenVerifier:
    if requests is None:
        requests = []
    return FirebaseTokenVerifier(PROJECT, transport=google_keys_server(requests))


def verify(token: str, verifier: FirebaseTokenVerifier | None = None) -> CurrentUser:
    return asyncio.run((verifier or make_verifier()).verify(token))


# ---------- the verifier on its own ----------


def test_valid_token_gives_the_user() -> None:
    user = verify(make_token())

    assert user.id == "alice-uid"
    assert user.email == "alice@example.com"


@pytest.mark.parametrize(
    "make_bad_token",
    [
        lambda: make_token(exp=int(time.time()) - 1),
        lambda: make_token(aud="someone-elses-project"),
        lambda: make_token(iss="https://securetoken.google.com/someone-else"),
        lambda: make_token(iat=int(time.time()) + 600),
        lambda: make_token(auth_time=int(time.time()) + 600),
        lambda: make_token(sub=""),
        lambda: make_token(sub=None),
        lambda: make_token(auth_time=None),
        lambda: make_token(key=STRANGER_KEY),
        lambda: make_token(kid="unknown-key"),
        lambda: make_token()[:-4] + "abcd",
        lambda: jwt.encode({"sub": "alice-uid"}, "s" * 32, algorithm="HS256"),
        lambda: jwt.encode({"sub": "alice-uid"}, None, algorithm="none"),
        lambda: "not-a-token",
    ],
    ids=[
        "expired",
        "another app",
        "wrong issuer",
        "issued in future",
        "signed in in future",
        "empty user id",
        "no user id",
        "no sign-in time",
        "signed by a stranger",
        "unknown key id",
        "edited signature",
        "shared-secret algorithm",
        "no signature",
        "garbage",
    ],
)
def test_bad_tokens_are_rejected(make_bad_token: Callable[[], str]) -> None:
    with pytest.raises(InvalidTokenError):
        verify(make_bad_token())


def test_google_keys_are_downloaded_once_and_reused() -> None:
    requests: list[httpx2.Request] = []
    verifier = make_verifier(requests)

    async def verify_three_times() -> None:
        for _ in range(3):
            await verifier.verify(make_token())

    asyncio.run(verify_three_times())

    assert len(requests) == 1


def test_keys_unavailable() -> None:
    verifier = FirebaseTokenVerifier(
        PROJECT, transport=httpx2.MockTransport(lambda request: httpx2.Response(500))
    )

    with pytest.raises(AuthUnavailableError):
        verify(make_token(), verifier)


# ---------- the login check inside the real app ----------


@pytest.fixture
def app_client(settings: Settings) -> Iterator[TestClient]:
    """The real app with its real login check, using our pretend Google keys."""
    app: FastAPI = create_app(settings)
    verifier = make_verifier()
    app.dependency_overrides[get_token_verifier] = lambda: verifier
    with TestClient(app) as client:
        yield client


def test_health_needs_no_login(app_client: TestClient) -> None:
    assert app_client.get("/health").status_code == 200


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/conversations"),
        ("GET", "/conversations/1"),
        ("DELETE", "/conversations/1"),
        ("POST", "/chat"),
    ],
)
def test_routes_need_a_login(app_client: TestClient, method: str, path: str) -> None:
    response = app_client.request(method, path, json={"content": "hi"})

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_bad_token_is_401(app_client: TestClient) -> None:
    expired = make_token(exp=int(time.time()) - 1)

    response = app_client.get(
        "/conversations", headers={"Authorization": f"Bearer {expired}"}
    )

    assert response.status_code == 401


def test_valid_token_lets_you_in(app_client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {make_token()}"}

    response = app_client.post("/chat", json={"content": "hello"}, headers=headers)
    assert response.status_code == 200

    assert [
        c["title"] for c in app_client.get("/conversations", headers=headers).json()
    ] == ["hello"]


def test_api_refuses_to_start_without_firebase_project(settings: Settings) -> None:
    settings.firebase_project_id = None

    with (
        pytest.raises(RuntimeError, match="FIREBASE_PROJECT_ID"),
        TestClient(create_app(settings)),
    ):
        pass
