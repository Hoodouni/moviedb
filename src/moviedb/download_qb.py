"""qBittorrent WebUI push (L2)."""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

import httpx

from moviedb.errors import MoviedbError, TransportError


class QbError(MoviedbError):
    pass


def qb_login(
    base_url: str,
    username: str,
    password: str,
    *,
    timeout: float = 15.0,
) -> httpx.Client:
    base = base_url.rstrip("/") + "/"
    client = httpx.Client(base_url=base, timeout=timeout, follow_redirects=True)
    try:
        r = client.post(
            "api/v2/auth/login",
            data={"username": username, "password": password},
        )
    except httpx.HTTPError as e:
        client.close()
        raise TransportError(str(e)) from e
    if r.status_code >= 400 or r.text.strip().lower() not in {"ok.", "ok"}:
        client.close()
        raise QbError(f"qb login failed: HTTP {r.status_code} {r.text[:80]}")
    return client


def qb_add_magnet(
    client: httpx.Client,
    magnet: str,
    *,
    category: str = "",
    savepath: str = "",
) -> None:
    data: dict[str, Any] = {"urls": magnet}
    if category:
        data["category"] = category
    if savepath:
        data["savepath"] = savepath
    try:
        r = client.post("api/v2/torrents/add", data=data)
    except httpx.HTTPError as e:
        raise TransportError(str(e)) from e
    if r.status_code >= 400:
        raise QbError(f"qb add failed: HTTP {r.status_code} {r.text[:120]}")
