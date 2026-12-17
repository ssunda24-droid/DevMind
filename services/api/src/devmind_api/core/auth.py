"""The login check every protected route uses: `user: CurrentUserDep`."""

import logging
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from devmind_api.integrations.auth.base import (
    AuthUnavailableError,
    CurrentUser,
    InvalidTokenError,
)
from devmind_api.integrations.auth.firebase import FirebaseTokenVerifier

logger = logging.getLogger(__name__)

# Reads the "Authorization: Bearer <token>" header. auto_error=False lets us
# send our own friendly message when it's missing.
bearer = HTTPBearer(auto_error=False)


def get_token_verifier(request: Request) -> FirebaseTokenVerifier:
    """The verifier create_app() made at startup (it remembers Google's keys)."""
    return request.app.state.token_verifier


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    verifier: Annotated[FirebaseTokenVerifier, Depends(get_token_verifier)],
) -> CurrentUser:
    if credentials is None:
        raise HTTPException(
            401, "Please sign in.", headers={"WWW-Authenticate": "Bearer"}
        )
    try:
        return await verifier.verify(credentials.credentials)
    except InvalidTokenError as error:
        logger.info("Rejected token: %s", error)
        raise HTTPException(
            401,
            "Your sign-in has expired or is not valid. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    except AuthUnavailableError as error:
        logger.error("Login check failed: %s", error)
        raise HTTPException(
            503, "Sign-in can't be checked right now. Please try again."
        ) from error


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]
