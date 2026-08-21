"""Export / import user collections snapshot."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from moviedb.client import JavdbClient


def _page_all(fetch, *, max_pages: int = 50) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for page in range(1, max_pages + 1):
        items = fetch(page)
        if not items:
            break
        for it in items:
            if not isinstance(it, dict):
                continue
            iid = str(it.get("id") or "")
            if iid and iid in seen:
                continue
            if iid:
                seen.add(iid)
            out.append(it)
        if len(items) < 10:
            break
    return out


def _movies(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        m = data.get("movies")
        if isinstance(m, list):
            return [x for x in m if isinstance(x, dict)]
    return []


def _actors(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        for k in ("actors", "collected_actors"):
            a = data.get(k)
            if isinstance(a, list):
                return [x for x in a if isinstance(x, dict)]
    return []


def _lists(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        for k in ("lists", "data"):
            a = data.get(k)
            if isinstance(a, list):
                return [x for x in a if isinstance(x, dict)]
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    return []


def export_snapshot(client: JavdbClient) -> dict[str, Any]:
    actors = _page_all(
        lambda p: _actors(client.collected_actors(page=p).data)
    )
    want = _page_all(
        lambda p: _movies(client.review_movies("want_watch", page=p).data)
    )
    watched = _page_all(
        lambda p: _movies(client.review_movies("watched", page=p).data)
    )
    lists = _page_all(lambda p: _lists(client.lists_simple(page=p).data))
    return {
        "exported_at": int(time.time()),
        "version": 1,
        "collected_actors": actors,
        "want_watch": want,
        "watched": watched,
        "lists": lists,
    }


def write_export(path: Path | str, snapshot: dict[str, Any]) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def load_export(path: Path | str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def import_snapshot(
    client: JavdbClient,
    snapshot: dict[str, Any],
    *,
    actors: bool = True,
    want: bool = True,
    lists: bool = False,
) -> dict[str, int]:
    """Best-effort re-apply. lists=False by default (ids may not recreate)."""
    stats = {"actors": 0, "want": 0, "errors": 0}
    if actors:
        for a in snapshot.get("collected_actors") or []:
            if not isinstance(a, dict):
                continue
            aid = str(a.get("id") or "")
            if not aid:
                continue
            try:
                client.actor_collect_action(aid, "collect")
                stats["actors"] += 1
            except Exception:
                stats["errors"] += 1
    if want:
        for m in snapshot.get("want_watch") or []:
            if not isinstance(m, dict):
                continue
            mid = str(m.get("id") or "")
            if not mid:
                continue
            try:
                client.post_review(mid, "want_watch")
                stats["want"] += 1
            except Exception:
                stats["errors"] += 1
    return stats
