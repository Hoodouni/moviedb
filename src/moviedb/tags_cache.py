"""Local tag taxonomy cache (docs/recon/tags.json or config dir)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DEFAULT_REPO_TAGS = (
    Path(__file__).resolve().parent / "data" / "tags.json"
)
CONFIG_TAGS = Path.home() / ".config" / "moviedb" / "tags.json"


def default_tags_path() -> Path:
    if CONFIG_TAGS.is_file():
        return CONFIG_TAGS
    return DEFAULT_REPO_TAGS


def load_tags_doc(path: Path | str | None = None) -> dict[str, Any]:
    p = Path(path) if path else default_tags_path()
    if not p.is_file():
        raise FileNotFoundError(f"tags cache missing: {p}")
    with p.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("tags doc must be object keyed by zone digit")
    return data


def iter_zone_tags(doc: dict[str, Any], zone_digit: int | str) -> list[dict[str, str]]:
    """Flatten tags for a zone to [{id, name}, ...]."""
    key = str(zone_digit)
    block = doc.get(key) or doc.get(int(key))  # type: ignore[arg-type]
    if not block:
        return []
    cats = block.get("tags") if isinstance(block, dict) else block
    out: list[dict[str, str]] = []
    if not isinstance(cats, list):
        return out
    for cat in cats:
        if not isinstance(cat, dict):
            continue
        for t in cat.get("tags") or []:
            if not isinstance(t, dict):
                continue
            tid = str(t.get("id") or "")
            name = str(t.get("name") or "")
            if tid and tid not in MAIN_SKIP:
                out.append({"id": tid, "name": name})
    return out


MAIN_SKIP = frozenset("pmcsiv")


def build_tag_index(doc: dict[str, Any], zone_digit: int | str) -> dict[str, str]:
    """Map lower(name) / folded name / id → id for a zone."""
    from moviedb.tag_canon import normalize_label

    idx: dict[str, str] = {}
    for t in iter_zone_tags(doc, zone_digit):
        idx[t["id"].lower()] = t["id"]
        if t["name"]:
            idx[t["name"].casefold()] = t["id"]
            folded = normalize_label(t["name"])
            if folded:
                idx[folded] = t["id"]
    return idx
