"""Stable machine-readable envelope for CLI --json / future agent tools / Web.

Shape (foundation dual-track §4):
  { "ok", "action", "data", "error", "meta" }

Exit codes when emitting from CLI:
  0 ok
  1 business / remote / not_found
  2 ambiguous | validation | auth_required | auth_expired
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from moviedb.errors import (
    ApiError,
    AuthExpired,
    AuthRequired,
    MoviedbError,
    NotFound,
    RateLimited,
    TransportError,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2  # ambiguous / validation / auth

# error.code values agent may switch on
CODE_AMBIGUOUS = "ambiguous"
CODE_NOT_FOUND = "not_found"
CODE_AUTH_REQUIRED = "auth_required"
CODE_AUTH_EXPIRED = "auth_expired"
CODE_RATE_LIMITED = "rate_limited"
CODE_REMOTE = "remote"
CODE_VALIDATION = "validation"
CODE_INTERNAL = "internal"

_USAGE_CODES = frozenset(
    {CODE_AMBIGUOUS, CODE_VALIDATION, CODE_AUTH_REQUIRED, CODE_AUTH_EXPIRED}
)

# Web /api HTTP mapping (JavDB auth is 403 so it does not collide with UI-token 401)
_HTTP_BY_CODE = {
    CODE_VALIDATION: 400,
    CODE_NOT_FOUND: 404,
    CODE_AUTH_REQUIRED: 403,
    CODE_AUTH_EXPIRED: 403,
    CODE_AMBIGUOUS: 409,
    CODE_RATE_LIMITED: 429,
    CODE_REMOTE: 502,
    CODE_INTERNAL: 500,
}


@dataclass
class ToolResult:
    ok: bool
    action: str
    data: Any = None
    error: dict[str, Any] | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "action": self.action,
            "data": self.data,
            "error": self.error,
            "meta": dict(self.meta or {}),
        }

    def exit_code(self) -> int:
        if self.ok:
            return EXIT_OK
        code = str((self.error or {}).get("code") or "")
        if code in _USAGE_CODES:
            return EXIT_USAGE
        return EXIT_ERROR


def http_status(result: ToolResult) -> int:
    """Map ToolResult → HTTP status for Web /api (same envelope as CLI --json)."""
    if result.ok:
        return 200
    code = str((result.error or {}).get("code") or "")
    return _HTTP_BY_CODE.get(code, 500)


def ok_result(
    action: str,
    data: Any = None,
    *,
    meta: dict[str, Any] | None = None,
) -> ToolResult:
    return ToolResult(ok=True, action=action, data=data, error=None, meta=meta or {})


def fail_result(
    action: str,
    code: str,
    message: str,
    *,
    candidates: list[dict[str, Any]] | None = None,
    meta: dict[str, Any] | None = None,
    data: Any = None,
) -> ToolResult:
    err: dict[str, Any] = {"code": code, "message": message}
    if candidates is not None:
        err["candidates"] = candidates
    return ToolResult(
        ok=False, action=action, data=data, error=err, meta=meta or {}
    )


def from_exception(action: str, exc: BaseException) -> ToolResult:
    """Map domain exceptions → ToolResult (never raises)."""
    # local import avoids circular: resolve → contract not used by resolve
    from moviedb.resolve import AmbiguousError

    if isinstance(exc, AmbiguousError):
        return fail_result(
            action,
            CODE_AMBIGUOUS,
            str(exc) or "ambiguous",
            candidates=list(exc.candidates or []),
        )
    if isinstance(exc, AuthRequired):
        return fail_result(action, CODE_AUTH_REQUIRED, str(exc) or "login required")
    if isinstance(exc, AuthExpired):
        return fail_result(action, CODE_AUTH_EXPIRED, str(exc) or "re-login required")
    if isinstance(exc, NotFound):
        return fail_result(action, CODE_NOT_FOUND, str(exc) or "not found")
    if isinstance(exc, RateLimited):
        return fail_result(action, CODE_RATE_LIMITED, str(exc) or "rate limited")
    if isinstance(exc, (ApiError, TransportError)):
        return fail_result(action, CODE_REMOTE, str(exc) or "remote error")
    if isinstance(exc, ValueError):
        return fail_result(action, CODE_VALIDATION, str(exc) or "validation error")
    if isinstance(exc, MoviedbError):
        return fail_result(action, CODE_REMOTE, str(exc) or "error")
    return fail_result(
        action, CODE_INTERNAL, f"{type(exc).__name__}: {exc}"
    )


def slim_movie(m: dict[str, Any]) -> dict[str, Any]:
    """Stable movie row for lists (works / top / queue / tag search)."""
    out: dict[str, Any] = {
        "id": m.get("id"),
        "number": m.get("number"),
        "title": m.get("title") or m.get("origin_title") or m.get("name"),
        "release_date": (str(m.get("release_date") or m.get("date") or "")[:10] or None),
        "score": m.get("score"),
        "has_cnsub": m.get("has_cnsub"),
        "magnets_count": m.get("magnets_count"),
        "ranking": m.get("ranking"),
    }
    if m.get("tags_canon") is not None:
        out["tags_canon"] = m.get("tags_canon")
    if m.get("canons") is not None:
        out["tags_canon"] = m.get("canons") if out.get("tags_canon") is None else out["tags_canon"]
        out["canons"] = m.get("canons")
    if m.get("status") is not None:
        out["status"] = m.get("status")
    cover = m.get("cover_url") or m.get("image") or m.get("image_url")
    if cover:
        out["cover_url"] = cover
    thumb = m.get("thumb_url")
    if thumb:
        out["thumb_url"] = thumb
    elif cover:
        out["thumb_url"] = cover
    # drop Nones for compactness? keep keys for stable schema
    return out
