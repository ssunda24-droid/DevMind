"""Who is making a request, and what can go wrong when checking."""

from pydantic import BaseModel


class CurrentUser(BaseModel):
    id: str  # Firebase's user id ("uid"); never changes for a person
    email: str | None = None
    name: str | None = None


class InvalidTokenError(Exception):
    """The token is missing, fake, edited, expired or meant for another app."""


class AuthUnavailableError(Exception):
    """We couldn't check the token right now (e.g. Google's keys didn't load)."""
