from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from moviedb.client import JavdbClient
from moviedb.errors import ApiError, AuthRequired
from moviedb.models import AuthState

DEFAULT_AUTH_PATH = Path.home() / ".config" / "moviedb" / "auth.json"


def load_auth(path: Path | None = None) -> AuthState | None:
    p = path or DEFAULT_AUTH_PATH
    if not p.is_file():
        return None
    return AuthState.model_validate_json(p.read_text(encoding="utf-8"))


def save_auth(state: AuthState, path: Path | None = None) -> Path:
    p = path or DEFAULT_AUTH_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(state.model_dump_json(indent=2), encoding="utf-8")
    os.chmod(p, 0o600)
    return p


def _extract_token(data: Any) -> str | None:
    if data is None:
        return None
    if isinstance(data, str) and data:
        return data
    if not isinstance(data, dict):
        return None
    for key in ("token", "auth_token", "access_token", "jwt"):
        v = data.get(key)
        if isinstance(v, str) and v:
            return v
    user = data.get("user")
    if isinstance(user, dict):
        for key in ("token", "auth_token", "access_token"):
            v = user.get(key)
            if isinstance(v, str) and v:
                return v
    session = data.get("session")
    if isinstance(session, dict):
        for key in ("token", "auth_token", "access_token"):
            v = session.get(key)
            if isinstance(v, str) and v:
                return v
    return None


def login(
    client: JavdbClient,
    username: str,
    password: str,
    *,
    device: dict[str, str] | None = None,
) -> AuthState:
    """POST /api/v1/sessions — field names verified in docs/recon/auth-flow.md."""
    form: dict[str, Any] = {
        "username": username,
        "password": password,
    }
    if device:
        form.update(device)

    # App client uses POST form (x-www-form-urlencoded), not JSON body.
    env = client.post_form("/api/v1/sessions", form)

    token = _extract_token(env.data)
    if not token:
        raise AuthRequired(
            f"login succeeded envelope but no token in data: {type(env.data)}"
        )

    state = AuthState(
        token=token,
        username=username,
        saved_at=int(time.time()),
        device_uuid=client.config.device_uuid,
    )
    client.set_token(token)
    return state
