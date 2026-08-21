from __future__ import annotations


class MoviedbError(Exception):
    """Base error for moviedb client."""


class SignatureRejected(MoviedbError):
    """Server rejected jdsignature or required signature params."""


class AuthRequired(MoviedbError):
    """Bearer token missing or login required."""


class AuthExpired(MoviedbError):
    """Bearer token invalid/expired; re-login needed."""


class RateLimited(MoviedbError):
    """Rate limited by server."""


class NotFound(MoviedbError):
    """Resource not found."""


class TransportError(MoviedbError):
    """Network / TLS / transport failure."""


class ApiError(MoviedbError):
    """Generic API business error (success != 1)."""

    def __init__(self, action: str | None, message: str | None):
        self.action = action
        self.message = message
        super().__init__(f"{action or 'ApiError'}: {message or ''}".strip())
