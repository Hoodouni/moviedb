"""External play-page candidates (not hosted by us).

MissAV is often Cloudflare-blocked; uncensored titles usually live on
Jable / NJAV / SupJAV. We always return openable URLs; probing is optional.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from moviedb.missav import missav_candidates, number_slug as missav_slug

number_slug = missav_slug

_UNCEN_PREFIX = re.compile(
    r"^(fc2|heyzo|1pondo|1pon|carib|caribbean|caribbeancom|"
    r"tokyo-?hot|tokyohot|paco|10mu|gachinco|kin8|muramura|"
    r"c0930|h4610|h0930|heydouga|heyzo)",
    re.I,
)


def is_uncensored_number(number: str) -> bool:
    slug = number_slug(number)
    if not slug:
        return False
    if slug.startswith("fc2"):
        return True
    head = slug.split("-", 1)[0]
    return bool(_UNCEN_PREFIX.match(head) or _UNCEN_PREFIX.match(slug))


def play_source_candidates(
    number: str,
    *,
    uncensored: bool | None = None,
) -> list[dict[str, str]]:
    slug = number_slug(number)
    if not slug:
        return []
    raw = (number or "").strip() or slug
    q = quote(raw)
    uncen = is_uncensored_number(number) if uncensored is None else uncensored

    missav = missav_candidates(number)
    missav_url = missav[0] if missav else f"https://missav.ws/{slug}"
    search_url = f"https://missav.ws/search/{quote(slug)}"

    items: list[dict[str, str]] = [
        {"name": "MissAV", "url": missav_url, "kind": "stream"},
        {"name": "Jable", "url": f"https://jable.tv/videos/{slug}/", "kind": "stream"},
        {"name": "NJAV", "url": f"https://njav.tv/zh/v/{slug}", "kind": "stream"},
        {
            "name": "SupJAV",
            "url": f"https://supjav.com/?s={q}",
            "kind": "search",
        },
        {
            "name": "MissAV 搜索",
            "url": search_url,
            "kind": "search",
        },
    ]
    if uncen:
        order = ("Jable", "NJAV", "SupJAV", "MissAV", "MissAV 搜索")
        rank = {n: i for i, n in enumerate(order)}
        items.sort(key=lambda s: rank.get(s["name"], 99))
    return items


def resolve_play_sources(
    number: str,
    *,
    uncensored: bool | None = None,
) -> dict[str, Any]:
    """Return candidate list. Does not raise; callers may probe later."""
    srcs = play_source_candidates(number, uncensored=uncensored)
    return {
        "ok": bool(srcs),
        "number": number,
        "slug": number_slug(number),
        "uncensored": is_uncensored_number(number)
        if uncensored is None
        else uncensored,
        "sources": srcs,
    }
