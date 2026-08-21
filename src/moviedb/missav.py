"""MissAV external play-link helpers (best-effort URL candidates)."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

import httpx

DEFAULT_BASE = "https://missav.ws"
# Common mirror prefixes observed on MissAV; first hits vary by title.
_DM_PREFIXES = (
    "",
    "cn/",
    "dm1/",
    "dm4/",
    "dm8/",
    "dm12/",
    "dm16/",
    "dm20/",
    "dm24/",
    "dm32/",
    "dm36/",
    "dm40/",
    "dm44/",
    "dm48/",
    "dm52/",
)


def number_slug(number: str) -> str:
    s = (number or "").strip().lower()
    s = s.replace("_", "-").replace(" ", "-")
    s = re.sub(r"-+", "-", s)
    # FC2-PPV-1234567 already fine
    return s


def missav_candidates(number: str, *, base: str = DEFAULT_BASE) -> list[str]:
    slug = number_slug(number)
    if not slug:
        return []
    base = base.rstrip("/") + "/"
    out: list[str] = []
    for p in _DM_PREFIXES:
        out.append(f"{base}{p}{slug}")
    # search fallback (Cloudflare may challenge; still useful for humans)
    out.append(f"{base}search/{quote(slug)}")
    # unique
    seen: set[str] = set()
    uniq: list[str] = []
    for u in out:
        if u not in seen:
            seen.add(u)
            uniq.append(u)
    return uniq


def _title_ok(title: str, slug: str) -> bool:
    t = title.casefold()
    if "just a moment" in t or "cloudflare" in t:
        return False
    # homepage-ish generic titles
    if t.strip() in {
        "missav | 免費高清av在線看",
        "missav | 免费高清av在线看",
        "missav",
    }:
        return False
    # slug core before first digit block
    core = slug
    if core and core.split("-")[0] in t.replace(" ", ""):
        return True
    # full slug without dashes
    if core.replace("-", "") and core.replace("-", "") in t.replace("-", "").replace(" ", ""):
        return True
    return slug[:6] in t


def resolve_missav_url(
    number: str,
    *,
    base: str = DEFAULT_BASE,
    timeout: float = 6.0,
    max_try: int = 8,
) -> dict[str, Any]:
    """Probe candidates; return first URL whose HTML title looks like the number."""
    cands = missav_candidates(number, base=base)
    tried: list[str] = []
    headers = {
        "user-agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "accept-language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    slug = number_slug(number)
    with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as hx:
        for u in cands[:max_try]:
            tried.append(u)
            try:
                r = hx.get(u)
            except httpx.HTTPError:
                continue
            if r.status_code != 200:
                continue
            m = re.search(r"<title>([^<]+)</title>", r.text, re.I)
            title = (m.group(1) if m else "").strip()
            if _title_ok(title, slug):
                return {
                    "ok": True,
                    "url": str(r.url),
                    "title": title,
                    "slug": slug,
                    "candidates": cands,
                    "tried": tried,
                }
    return {
        "ok": False,
        "url": cands[0] if cands else "",
        "title": None,
        "slug": slug,
        "candidates": cands,
        "tried": tried,
        "note": "no verified hit; open primary or search candidate",
    }
