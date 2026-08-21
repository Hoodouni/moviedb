"""Gfriends actress avatar index (Filetree.json).

Index: https://raw.githubusercontent.com/gfriends/gfriends/master/Filetree.json
Images: Content/{bucket}/{filename}
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

FILETREE_URL = (
    "https://raw.githubusercontent.com/gfriends/gfriends/master/Filetree.json"
)
# jsDelivr often faster / more reachable
CDN_BASES = (
    "https://cdn.jsdelivr.net/gh/gfriends/gfriends@master/Content",
    "https://raw.githubusercontent.com/gfriends/gfriends/master/Content",
)

DEFAULT_CACHE = Path.home() / ".cache" / "moviedb" / "gfriends_filetree.json"
DEFAULT_TTL_SEC = 7 * 24 * 3600


def _norm_name(s: str) -> str:
    s = (s or "").strip().casefold()
    s = s.replace("　", " ")
    s = re.sub(r"\s+", "", s)
    s = s.replace("·", "").replace("・", "").replace(".", "")
    return s


def load_filetree(
    path: Path | None = None,
    *,
    ttl: int = DEFAULT_TTL_SEC,
    force: bool = False,
) -> dict[str, Any]:
    p = path or DEFAULT_CACHE
    if not force and p.is_file():
        age = time.time() - p.stat().st_mtime
        if age < ttl:
            return json.loads(p.read_text(encoding="utf-8"))
    with httpx.Client(timeout=60.0, follow_redirects=True) as hx:
        r = hx.get(FILETREE_URL, headers={"user-agent": "moviedb/0.1"})
        r.raise_for_status()
        data = r.json()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def build_name_index(tree: dict[str, Any]) -> dict[str, list[tuple[str, str]]]:
    """Map normalized actress name → [(bucket, filename), ...] best-last.

    Filetree Content is { bucket: { "Name.jpg": "Name.jpg?t=..." } }.
    """
    content = tree.get("Content") or tree
    if not isinstance(content, dict):
        return {}
    idx: dict[str, list[tuple[str, str]]] = {}
    for bucket, files in content.items():
        if bucket == "Information" or not isinstance(files, dict):
            continue
        for fname in files.keys():
            if not isinstance(fname, str):
                continue
            base = fname
            # strip AI-Fix- prefix for matching
            bare = re.sub(r"^AI-Fix-", "", base)
            bare = re.sub(r"\.(jpg|jpeg|png|webp)$", "", bare, flags=re.I)
            # multi variant Name-1
            name_core = re.sub(r"-\d+$", "", bare)
            for key in {bare, name_core}:
                n = _norm_name(key)
                if not n:
                    continue
                idx.setdefault(n, []).append((str(bucket), fname))
    return idx


def avatar_urls(bucket: str, filename: str) -> list[str]:
    path = f"{quote(bucket, safe='')}/{quote(filename, safe='')}"
    # filename may already be safe; Content paths use plain names
    path = f"{bucket}/{filename}"
    return [f"{base}/{path}" for base in CDN_BASES]


def find_avatars(
    names: list[str],
    index: dict[str, list[tuple[str, str]]],
) -> list[dict[str, Any]]:
    """Return candidate avatars for any of the given names (jp/zh/alias)."""
    hits: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for name in names:
        n = _norm_name(name)
        if not n or n not in index:
            continue
        for bucket, fname in index[n]:
            key = (bucket, fname)
            if key in seen:
                continue
            seen.add(key)
            hits.append(
                {
                    "bucket": bucket,
                    "filename": fname,
                    "urls": avatar_urls(bucket, fname),
                    "matched": name,
                }
            )
    return hits


def pick_best_avatar(hits: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not hits:
        return None
    # prefer AI-Fix and later buckets (Filetree notes quality ascending)
    def score(h: dict[str, Any]) -> tuple[int, int]:
        fn = h.get("filename") or ""
        ai = 1 if str(fn).startswith("AI-Fix-") else 0
        return (ai, len(hits) - hits.index(h))

    return max(hits, key=score)


class GfriendsResolver:
    def __init__(self, cache_path: Path | None = None):
        self.cache_path = cache_path or DEFAULT_CACHE
        self._tree: dict[str, Any] | None = None
        self._index: dict[str, list[tuple[str, str]]] | None = None

    def ensure(self, *, force: bool = False) -> None:
        if self._index is not None and not force:
            return
        self._tree = load_filetree(self.cache_path, force=force)
        self._index = build_name_index(self._tree)

    def resolve(self, names: list[str]) -> dict[str, Any] | None:
        self.ensure()
        assert self._index is not None
        hits = find_avatars(names, self._index)
        best = pick_best_avatar(hits)
        if not best:
            return None
        return {
            "url": (best.get("urls") or [None])[0],
            "urls": best.get("urls") or [],
            "bucket": best.get("bucket"),
            "filename": best.get("filename"),
            "matched": best.get("matched"),
            "candidates": len(hits),
        }
