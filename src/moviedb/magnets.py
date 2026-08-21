"""Magnet list filter / pick-best / URI."""

from __future__ import annotations

from typing import Any


def _truthy(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    if isinstance(v, str):
        return v.lower() in {"1", "true", "yes"}
    return False


def _int(v: Any) -> int:
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return int(v)
    if isinstance(v, str):
        n = 0
        for c in v.strip():
            if c < "0" or c > "9":
                break
            n = n * 10 + ord(c) - 48
        return n
    return 0


def magnets_from_data(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [m for m in data if isinstance(m, dict)]
    if isinstance(data, dict):
        m = data.get("magnets")
        if isinstance(m, list):
            return [x for x in m if isinstance(x, dict)]
    return []


def filter_magnets(
    magnets: list[dict[str, Any]],
    *,
    cnsub: bool = False,
    hd: bool = False,
    min_size: int = 0,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in magnets:
        if cnsub and not _truthy(m.get("cnsub")):
            continue
        if hd and not _truthy(m.get("hd")):
            continue
        if min_size > 0 and _int(m.get("size")) < min_size:
            continue
        out.append(m)
    return out


def _better(a: dict[str, Any], b: dict[str, Any]) -> bool:
    ac, bc = int(_truthy(a.get("cnsub"))), int(_truthy(b.get("cnsub")))
    if ac != bc:
        return ac > bc
    ah, bh = int(_truthy(a.get("hd"))), int(_truthy(b.get("hd")))
    if ah != bh:
        return ah > bh
    asz, bsz = _int(a.get("size")), _int(b.get("size"))
    if asz != bsz:
        return asz > bsz
    return _int(a.get("files_count")) > _int(b.get("files_count"))


def pick_best_magnet(magnets: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not magnets:
        return None
    best = magnets[0]
    for m in magnets[1:]:
        if _better(m, best):
            best = m
    return best


def magnet_uri(m: dict[str, Any] | None) -> str:
    if not m:
        return ""
    h = str(m.get("hash") or "").strip()
    if not h:
        return ""
    name = str(m.get("name") or m.get("title") or "").strip()
    uri = f"magnet:?xt=urn:btih:{h}"
    if name:
        from urllib.parse import quote

        uri += f"&dn={quote(name)}"
    return uri
