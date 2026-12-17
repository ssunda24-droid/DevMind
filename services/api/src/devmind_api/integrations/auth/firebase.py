"""Checks Firebase ID tokens ("wristbands"), following Firebase's rules:
https://firebase.google.com/docs/auth/admin/verify-id-tokens#verify_id_tokens_using_a_third-party_jwt_library
"""

import asyncio
import re
import time

import httpx2
import jwt
from cryptography import x509

from devmind_api.integrations.auth.base import (
    AuthUnavailableError,
    CurrentUser,
    InvalidTokenError,
)

# Google's current public keys for Firebase tokens. Anyone can read them; only
# Google has the matching private keys, so only Google can sign valid tokens.
GOOGLE_KEYS_URL = (
    "https://www.googleapis.com/robot/v1/metadata/x509/"
    "securetoken@system.gserviceaccount.com"
)


class FirebaseTokenVerifier:
    def __init__(
        self, project_id: str, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        self._project_id = project_id
        self._transport = transport  # tests pass a fake network here
        self._keys: dict[str, object] = {}  # key id -> public key
        self._keys_expire_at = 0.0
        self._lock = asyncio.Lock()

    async def verify(self, token: str) -> CurrentUser:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as error:
            raise InvalidTokenError("Not a valid token") from error
        # Only accept Google's algorithm. Never let the token choose (e.g. "none").
        if header.get("alg") != "RS256":
            raise InvalidTokenError("Wrong signing algorithm")

        keys = await self._public_keys()
        key = keys.get(header.get("kid", ""))
        if key is None:
            raise InvalidTokenError("Signed with an unknown key")

        try:
            claims = jwt.decode(
                token,
                key,  # type: ignore[arg-type]
                algorithms=["RS256"],
                audience=self._project_id,
                issuer=f"https://securetoken.google.com/{self._project_id}",
                options={"require": ["exp", "iat", "aud", "iss", "sub", "auth_time"]},
            )
        except jwt.PyJWTError as error:  # bad signature, expired, wrong app, ...
            raise InvalidTokenError(str(error)) from error

        now = time.time()
        if claims["iat"] > now or claims["auth_time"] > now:
            raise InvalidTokenError("Token times are in the future")
        if not isinstance(claims["sub"], str) or not claims["sub"]:
            raise InvalidTokenError("Token has no user id")

        return CurrentUser(
            id=claims["sub"], email=claims.get("email"), name=claims.get("name")
        )

    async def _public_keys(self) -> dict[str, object]:
        # The lock makes many simultaneous requests share one download.
        async with self._lock:
            if time.time() >= self._keys_expire_at:
                await self._download_keys()
            return self._keys

    async def _download_keys(self) -> None:
        try:
            async with httpx2.AsyncClient(
                transport=self._transport, timeout=10
            ) as client:
                response = await client.get(GOOGLE_KEYS_URL)
            response.raise_for_status()
            certificates: dict[str, str] = response.json()
            keys = {
                key_id: x509.load_pem_x509_certificate(pem.encode()).public_key()
                for key_id, pem in certificates.items()
            }
        except (httpx2.HTTPError, ValueError, AttributeError) as error:
            raise AuthUnavailableError(
                f"Could not load Google's keys: {error!r}"
            ) from error

        # Google says how long the keys stay valid, e.g. "max-age=19800".
        match = re.search(r"max-age=(\d+)", response.headers.get("cache-control", ""))
        self._keys = keys
        self._keys_expire_at = time.time() + (int(match.group(1)) if match else 0)
