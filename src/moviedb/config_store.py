"""User config (~/.config/moviedb/config.json)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "moviedb" / "config.json"

DEFAULTS: dict[str, Any] = {
    "zone": "censored",
    "exclude_actors": [],
    "exclude_tags": [],
    "proxy": None,
    "qb": {
        "url": "http://127.0.0.1:8080",
        "user": "admin",
        "password": "",
        "category": "jav",
        "savepath": "",
    },
    "web_base": "https://javdb.com",
}


def load_config(path: Path | None = None) -> dict[str, Any]:
    p = path or DEFAULT_CONFIG_PATH
    cfg = json.loads(json.dumps(DEFAULTS))  # deep-ish copy via json
    if p.is_file():
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            cfg = _merge(cfg, raw)
    return cfg


def save_config(cfg: dict[str, Any], path: Path | None = None) -> Path:
    p = path or DEFAULT_CONFIG_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(p, 0o600)
    return p


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def config_get(cfg: dict[str, Any], key: str) -> Any:
    cur: Any = cfg
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def config_set(cfg: dict[str, Any], key: str, value: Any) -> dict[str, Any]:
    parts = key.split(".")
    cur = cfg
    for p in parts[:-1]:
        nxt = cur.get(p)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[p] = nxt
        cur = nxt
    # coerce common types
    if isinstance(value, str):
        if value.lower() in {"true", "false"}:
            value = value.lower() == "true"
        else:
            try:
                if value.isdigit() or (value.startswith("-") and value[1:].isdigit()):
                    value = int(value)
            except Exception:
                pass
    cur[parts[-1]] = value
    return cfg


def add_exclude(cfg: dict[str, Any], kind: str, ref: str) -> dict[str, Any]:
    key = "exclude_actors" if kind == "actor" else "exclude_tags"
    lst = list(cfg.get(key) or [])
    if ref not in lst:
        lst.append(ref)
    cfg[key] = lst
    return cfg


def remove_exclude(cfg: dict[str, Any], kind: str, ref: str) -> dict[str, Any]:
    key = "exclude_actors" if kind == "actor" else "exclude_tags"
    cfg[key] = [x for x in (cfg.get(key) or []) if x != ref]
    return cfg
