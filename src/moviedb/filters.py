"""filter_by mask builders for /movies/tags and related APIs."""

from __future__ import annotations

ZONES: dict[str, int] = {
    "censored": 0,
    "uncensored": 1,
    "western": 2,
    "fc2": 3,
    "0": 0,
    "1": 1,
    "2": 2,
    "3": 3,
}

MAIN_FLAGS = frozenset("pmcsiv")

ENTITY_LETTERS: dict[str, str] = {
    "actor": "a",
    "series": "s",
    "maker": "m",
    "director": "d",
    "code": "c",
    "list": "l",
}


def parse_zone(zone: str) -> int:
    z = (zone or "").strip().lower()
    if z in ZONES:
        return ZONES[z]
    raise ValueError(
        f"zone must be censored|uncensored|western|fc2|0-3, got {zone!r}"
    )


def normalize_main(flags: list[str] | str | None) -> list[str]:
    if not flags:
        return []
    if isinstance(flags, str):
        s = flags.strip()
        if "," in s or " " in s:
            parts = s.replace(",", " ").split()
        elif s.isalpha() and set(s.lower()) <= MAIN_FLAGS:
            parts = list(s.lower())
        else:
            parts = [s]
    else:
        parts: list[str] = []
        for f in flags:
            f = f.strip()
            if not f:
                continue
            if len(f) > 1 and f.isalpha() and set(f.lower()) <= MAIN_FLAGS:
                parts.extend(list(f.lower()))
            else:
                parts.append(f)
    out: list[str] = []
    for p in parts:
        p = p.strip().lower()
        if not p:
            continue
        if p not in MAIN_FLAGS:
            raise ValueError(f"invalid main flag {p!r}; use p/m/c/s/i/v")
        if p not in out:
            out.append(p)
    return out


def build_tag_filter(
    zone: str,
    main: list[str] | None,
    tags: list[str] | None,
    year: str = "",
    month: str = "",
) -> str:
    z = parse_zone(zone)
    main_s = ",".join(normalize_main(main))
    tags_s = ",".join(tags or [])
    return f"{z}:t:{main_s}:{tags_s}:{year or ''}:{month or ''}:"


def build_entity_filter(
    kind: str,
    entity_id: str,
    zone: str,
    main: list[str] | None = None,
) -> str:
    z = parse_zone(zone)
    letter = ENTITY_LETTERS.get(kind)
    if not letter:
        raise ValueError(f"unknown entity kind: {kind}")
    base = f"{z}:{letter}:{entity_id}"
    m = normalize_main(main)
    if m:
        return base + ":" + ",".join(m) + "::"
    return base
