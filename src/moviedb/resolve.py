"""Resolve human refs (number/name) to API ids."""

from __future__ import annotations

from typing import Any

from moviedb.errors import MoviedbError, NotFound
from moviedb.filters import ENTITY_LETTERS, parse_zone
from moviedb.tags_cache import build_tag_index, load_tags_doc


class AmbiguousError(MoviedbError):
    def __init__(self, message: str, candidates: list[dict[str, Any]]):
        super().__init__(message)
        self.candidates = candidates


class ResolveNotFound(NotFound):
    pass


def _s(v: Any) -> str:
    if v is None:
        return ""
    return str(v)


def pick_movie_id(movies: list[dict[str, Any]], number: str) -> str:
    want = number.strip().upper()
    if not want:
        raise ResolveNotFound("empty number")
    for m in movies:
        if _s(m.get("number")).upper() == want:
            mid = _s(m.get("id"))
            if mid:
                return mid
            raise ResolveNotFound(f"match for {number} has no id")
    if movies:
        mid = _s(movies[0].get("id"))
        if mid:
            return mid
    raise ResolveNotFound(f"找不到番号: {number}")


_ZONE_TYPE = {
    "censored": 0,
    "uncensored": 1,
    "western": 2,
    "fc2": 3,
    "0": 0,
    "1": 1,
    "2": 2,
    "3": 3,
}


def _entity_type(it: dict[str, Any]) -> int | None:
    t = it.get("type")
    if t is None:
        return None
    try:
        return int(t)
    except (TypeError, ValueError):
        return None


def pick_entity_id(
    items: list[dict[str, Any]],
    ref: str,
    *,
    zone: str | None = None,
) -> str:
    ref_cf = ref.strip().casefold()
    if not ref_cf:
        raise ResolveNotFound("empty entity ref")
    exact: list[dict[str, Any]] = []
    for it in items:
        iid = _s(it.get("id"))
        names = [
            _s(it.get("name")),
            _s(it.get("name_zht")),
            _s(it.get("name_en")),
        ]
        other = _s(it.get("other_name"))
        if other:
            names.extend(p.strip() for p in other.replace("，", ",").split(",") if p.strip())
        if iid.casefold() == ref_cf:
            return iid
        if any(n.casefold() == ref_cf for n in names if n):
            exact.append(it)
    want_type = _ZONE_TYPE.get((zone or "").strip().lower())
    if len(exact) > 1 and want_type is not None:
        typed = [it for it in exact if _entity_type(it) == want_type]
        if len(typed) == 1:
            return _s(typed[0].get("id"))
        if typed:
            exact = typed
    if len(exact) == 1:
        return _s(exact[0].get("id"))
    if len(exact) > 1:
        raise AmbiguousError(f"ambiguous entity {ref!r}", exact)
    if items:
        pool = items
        if want_type is not None:
            typed = [it for it in items if _entity_type(it) == want_type]
            if typed:
                pool = typed
        mid = _s(pool[0].get("id"))
        if mid:
            return mid
    raise ResolveNotFound(f"no entity matching {ref!r}")


def resolve_tag_ids(
    refs: list[str],
    zone: str,
    doc: dict[str, Any],
    *,
    strict: bool = True,
    missing_out: list[str] | None = None,
) -> list[str]:
    if not refs:
        return []
    try:
        z = parse_zone(zone if zone != "all" else "censored")
    except ValueError:
        z = 0
    from moviedb.tag_canon import normalize_label

    idx = build_tag_index(doc, z)
    out: list[str] = []
    missing: list[str] = []
    for r in refs:
        r = r.strip()
        if not r:
            continue
        if r.isdigit() or (len(r) <= 6 and r.isalnum() and r.lower() in idx):
            tid = idx.get(r.lower(), r if r.isdigit() else "")
            if tid:
                if tid not in out:
                    out.append(tid)
                continue
        tid = idx.get(r.casefold()) or idx.get(normalize_label(r))
        if tid:
            if tid not in out:
                out.append(tid)
        else:
            # already an id?
            if r in {t for t in idx.values()}:
                if r not in out:
                    out.append(r)
            else:
                missing.append(r)
    if missing_out is not None:
        missing_out.extend(missing)
    if missing and strict:
        raise ResolveNotFound(f"unknown tags: {', '.join(missing)}")
    return out


_SEARCH_LIST_KEY = {
    "actor": "actors",
    "series": "series",
    "maker": "makers",
    "director": "directors",
    "code": "codes",
    "list": "lists",
    "movie": "movies",
}


class Resolver:
    def __init__(self, client: Any, *, tags_doc: dict[str, Any] | None = None):
        self.client = client
        self._tags_doc = tags_doc
        self._movie_cache: dict[str, str] = {}
        self._entity_cache: dict[tuple[str, str], str] = {}

    def _tags(self) -> dict[str, Any]:
        if self._tags_doc is None:
            self._tags_doc = load_tags_doc()
        return self._tags_doc

    def movie(self, ref: str) -> str:
        ref = ref.strip()
        if ref in self._movie_cache:
            return self._movie_cache[ref]
        # bare id heuristic: short alnum without hyphen often movie id
        if ref and "-" not in ref and not ref.isdigit():
            try:
                env = self.client.movie(ref)
                if env.ok:
                    data = env.data or {}
                    movie = data.get("movie") if isinstance(data, dict) else None
                    if isinstance(movie, dict) and movie.get("id"):
                        mid = _s(movie["id"])
                        self._movie_cache[ref] = mid
                        return mid
                    self._movie_cache[ref] = ref
                    return ref
            except MoviedbError:
                pass
        env = self.client.search(ref, type_="movie", zone="all")
        movies = []
        if isinstance(env.data, dict):
            movies = env.data.get("movies") or []
        mid = pick_movie_id(movies, ref) if any(
            _s(m.get("number")).upper() == ref.upper() for m in movies
        ) else pick_movie_id(movies, ref)
        self._movie_cache[ref] = mid
        return mid

    def entity(self, kind: str, ref: str, zone: str = "censored") -> str:
        if kind not in ENTITY_LETTERS:
            raise ValueError(f"unknown entity kind: {kind}")
        ref_s = ref.strip()
        # cache key includes zone — same name may map to different actor ids
        # (e.g. 大橋未久 有码 0JEb / 无码 21Jp)
        key = (kind, ref_s, (zone or "").strip().lower())
        if key in self._entity_cache:
            return self._entity_cache[key]

        # bare id: path hit only if type matches requested zone (when known)
        try:
            if kind == "actor" and ref_s and "-" not in ref_s and " " not in ref_s:
                env = self.client.actor(ref_s)
                if env.ok and isinstance(env.data, dict):
                    actor = env.data.get("actor") or env.data
                    if isinstance(actor, dict) and actor.get("id"):
                        eid = _s(actor["id"])
                        want = _ZONE_TYPE.get((zone or "").strip().lower())
                        at = _entity_type(actor)
                        if want is None or at is None or at == want:
                            self._entity_cache[key] = eid
                            return eid
        except MoviedbError:
            pass

        env = self.client.search(
            ref_s, type_=kind, zone=None  # actor list includes all types
        )
        items: list[dict[str, Any]] = []
        if isinstance(env.data, dict):
            list_key = _SEARCH_LIST_KEY.get(kind, kind + "s")
            items = env.data.get(list_key) or []
            if not items and kind == "actor":
                items = env.data.get("actors") or []
        eid = pick_entity_id(items, ref_s, zone=zone)
        self._entity_cache[key] = eid
        return eid

    def tags(
        self,
        refs: list[str],
        zone: str = "censored",
        *,
        strict: bool = True,
        missing_out: list[str] | None = None,
    ) -> list[str]:
        return resolve_tag_ids(
            refs, zone, self._tags(), strict=strict, missing_out=missing_out
        )
