"""Composite movie listing via /movies/tags masks."""

from __future__ import annotations

import random
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

from moviedb.client import JavdbClient
from moviedb.filters import build_entity_filter, build_tag_filter, normalize_main
from moviedb.resolve import Resolver
from moviedb.tag_canon import (
    canonize_movie_tags,
    expand_query_token,
    match_canons,
    to_canon,
)

# Back-compat alias map (tests / older callers). Prefer tag_canon.
TAG_APPROX: dict[str, tuple[str, ...]] = {
    "後入": ("後入", "后入", "背後插入", "站立後入", "背後位", "後背位"),
    "后入": ("後入", "后入", "背後插入", "站立後入", "背後位", "後背位"),
    "制服": ("制服", "校服", "水手服", "制服外套"),
    "jk": ("jk", "JK", "高中女生", "女高中生", "女學生", "學生妹", "制服", "校服", "水手服"),
    "高中女生": ("高中女生", "女高中生", "女學生", "學生妹", "jk", "JK"),
    "口球": ("口球", "口枷", "口塞"),
    "校服": ("校服", "制服", "水手服"),
    "水手服": ("水手服", "校服", "制服"),
}


@dataclass
class WorksQuery:
    actors: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    main: list[str] = field(default_factory=list)
    zone: str = "censored"
    year: str = ""
    month: str = ""
    list_id: str | None = None
    director: str | None = None
    maker: str | None = None
    code: str | None = None
    series: str | None = None
    sort: str = "release"
    order: str = "desc"
    page: int = 1
    limit: int = 20
    single: bool = False
    all_pages: bool = False
    max_pages: int = 50
    co_star: bool = False
    since: str = ""  # YYYY-MM-DD inclusive lower bound on release_date
    exclude_actors: list[str] = field(default_factory=list)
    exclude_tags: list[str] = field(default_factory=list)
    solo_strict: bool = False
    top_year: str | None = None  # "2026" | "all" | None
    random_n: int | None = None
    owned_mode: str | None = None  # owned|missing|None
    owned_numbers: set[str] | None = None


def _movies_from_env(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    movies = data.get("movies")
    if isinstance(movies, list):
        return [m for m in movies if isinstance(m, dict)]
    return []


def _fetch_entity_movies(
    client: JavdbClient,
    kind: str,
    eid: str,
    q: WorksQuery,
    main: list[str],
    filter_by_tags: str,
    *,
    force_all: bool = False,
) -> list[dict[str, Any]]:
    mask = build_entity_filter(kind, eid, q.zone, main or None)
    pages = q.max_pages if (q.all_pages or force_all) else 1
    all_movies: list[dict[str, Any]] = []
    seen: set[str] = set()
    page = 1 if force_all else q.page
    for _ in range(pages):
        env = client.movies_tags(
            filter_by=mask,
            filter_by_tags=filter_by_tags,
            sort_by=q.sort,
            order_by=q.order,
            page=page,
            limit=q.limit if not force_all else max(q.limit, 20),
        )
        batch = _movies_from_env(env.data)
        if not batch:
            break
        for m in batch:
            mid = str(m.get("id") or "")
            if mid and mid in seen:
                continue
            if mid:
                seen.add(mid)
            all_movies.append(m)
        if not force_all and not q.all_pages:
            break
        if len(batch) < (q.limit if not force_all else max(q.limit, 20)):
            break
        page += 1
    return all_movies


def _intersect_by_id(lists: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    if not lists:
        return []
    id_sets = []
    maps: list[dict[str, dict[str, Any]]] = []
    for lst in lists:
        m: dict[str, dict[str, Any]] = {}
        for item in lst:
            mid = str(item.get("id") or "")
            if mid:
                m[mid] = item
        maps.append(m)
        id_sets.append(set(m.keys()))
    common = set.intersection(*id_sets) if id_sets else set()
    # preserve order of first list
    out: list[dict[str, Any]] = []
    for mid in maps[0]:
        if mid in common:
            out.append(maps[0][mid])
    return out


def _release_date(m: dict[str, Any]) -> str:
    return str(m.get("release_date") or m.get("date") or "")[:10]


def _apply_since(movies: list[dict[str, Any]], since: str) -> list[dict[str, Any]]:
    if not since:
        return movies
    s = since[:10]
    return [m for m in movies if _release_date(m) >= s]


def _apply_excludes(
    movies: list[dict[str, Any]],
    *,
    exclude_actor_ids: set[str],
    exclude_tag_ids: set[str],
) -> list[dict[str, Any]]:
    if not exclude_actor_ids and not exclude_tag_ids:
        return movies
    out: list[dict[str, Any]] = []
    for m in movies:
        if exclude_actor_ids:
            actors = m.get("actors") or m.get("performers") or []
            ids: set[str] = set()
            if isinstance(actors, list):
                for a in actors:
                    if isinstance(a, dict) and a.get("id"):
                        ids.add(str(a["id"]))
                    elif isinstance(a, str):
                        ids.add(a)
            # also actor_ids field
            for k in ("actor_ids", "actors_ids"):
                v = m.get(k)
                if isinstance(v, list):
                    ids.update(str(x) for x in v)
            if ids & exclude_actor_ids:
                continue
        if exclude_tag_ids:
            tags = m.get("tags") or m.get("genres") or []
            tids: set[str] = set()
            if isinstance(tags, list):
                for t in tags:
                    if isinstance(t, dict) and t.get("id") is not None:
                        tids.add(str(t["id"]))
                    elif isinstance(t, (str, int)):
                        tids.add(str(t))
            if tids & exclude_tag_ids:
                continue
        out.append(m)
    return out


def _solo_strict_filter(
    client: JavdbClient, movies: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in movies:
        mid = str(m.get("id") or "")
        if not mid:
            continue
        try:
            env = client.movie(mid)
        except Exception:
            continue
        data = env.data or {}
        movie = data.get("movie") if isinstance(data, dict) else None
        if not isinstance(movie, dict):
            movie = data if isinstance(data, dict) else {}
        actors = movie.get("actors") or movie.get("performers") or []
        if isinstance(actors, list) and len(actors) == 1:
            out.append(m)
        elif not actors:
            # fall back: trust list payload
            la = m.get("actors") or []
            if isinstance(la, list) and len(la) == 1:
                out.append(m)
    return out


def fetch_top_movies(
    client: JavdbClient,
    year: str | None = None,
    *,
    max_pages: int = 40,
    workers: int = 8,
) -> list[dict[str, Any]]:
    """Paginate GET /movies/top until an empty page. Parallel page windows.

    Does **not** assume page size 20 — API currently returns 10/page; stop only
    on empty batch (or max_pages).
    """
    year_arg: int | str | None = None if year in (None, "all", "") else year
    workers = max(1, workers)
    by_page: dict[int, list[dict[str, Any]]] = {}

    def _fetch(page: int) -> tuple[int, list[dict[str, Any]]]:
        env = client.movies_top(year=year_arg, page=page)
        return page, _movies_from_env(env.data)

    page = 1
    while page <= max_pages:
        window = list(range(page, min(page + workers, max_pages + 1)))
        if len(window) == 1:
            p, batch = _fetch(window[0])
            by_page[p] = batch
        else:
            with ThreadPoolExecutor(max_workers=len(window)) as pool:
                futs = [pool.submit(_fetch, p) for p in window]
                for fut in as_completed(futs):
                    p, batch = fut.result()
                    by_page[p] = batch
        stop_at: int | None = None
        for p in window:
            if not by_page.get(p):
                stop_at = p
                break
        if stop_at is not None:
            # drop empty and any pages after first empty in this window
            for p in list(by_page):
                if p >= stop_at:
                    by_page.pop(p, None)
            break
        page = window[-1] + 1

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for p in sorted(by_page):
        for m in by_page[p]:
            mid = str(m.get("id") or "")
            if mid and mid in seen:
                continue
            if mid:
                seen.add(mid)
            out.append(m)
    return out


def _top_ids(client: JavdbClient, year: str | None) -> set[str]:
    return {
        str(m.get("id") or "")
        for m in fetch_top_movies(client, year=year)
        if m.get("id")
    }


def expand_tag_names(tags: list[str], *, approx: bool = False) -> set[str]:
    """Expand user tag refs to a set of detail-tag names (and raw ids)."""
    out: set[str] = set()
    for t in tags:
        raw = (t or "").strip()
        if not raw:
            continue
        out.add(raw)
        if not approx:
            continue
        out.update(expand_query_token(raw))
        key = raw.lower() if raw.lower() in TAG_APPROX else raw
        aliases = TAG_APPROX.get(key) or TAG_APPROX.get(raw)
        if aliases:
            out.update(aliases)
    return out


def _movie_tag_names(tags: Any) -> set[str]:
    names: set[str] = set()
    if not isinstance(tags, list):
        return names
    for t in tags:
        if isinstance(t, dict):
            if t.get("name") is not None:
                names.add(str(t["name"]))
            if t.get("id") is not None:
                names.add(str(t["id"]))
        elif isinstance(t, (str, int)):
            names.add(str(t))
    return names


def tags_match_movie(
    movie_tags: Any,
    required: list[str],
    *,
    match: str = "all",
    approx: bool = False,
) -> bool:
    """Whether detail tags satisfy required names.

    When approx=True (default path for top filter), use tag_canon.
    When approx=False, exact name/id string match only.
    """
    if not required:
        return True
    mode = (match or "all").lower()
    if approx:
        movie_c = canonize_movie_tags(movie_tags)
        return match_canons(movie_c, required, mode=mode)
    names = _movie_tag_names(movie_tags)
    names_l = {n.lower() for n in names}
    hits = 0
    for req in required:
        expanded = expand_tag_names([req], approx=False)
        exp_l = {x.lower() for x in expanded}
        if names_l & exp_l:
            hits += 1
        elif mode == "all":
            return False
    if mode == "any":
        return hits >= 1
    return hits == len([r for r in required if (r or "").strip()])


def filter_top_by_detail_tags(
    client: JavdbClient,
    required_tags: list[str],
    *,
    year: str | None = None,
    match: str = "all",
    approx: bool = False,
    workers: int = 8,
    max_pages: int = 40,
) -> list[dict[str, Any]]:
    """Fetch full top list, load each detail, keep movies whose tags match."""
    tops = fetch_top_movies(client, year=year, max_pages=max_pages, workers=workers)
    if not tops or not required_tags:
        return []

    def _detail(item: dict[str, Any]) -> dict[str, Any] | None:
        mid = str(item.get("id") or "")
        if not mid:
            return None
        try:
            # httpx.Client is thread-safe; reuse to keep MockTransport/token.
            env = client.movie(mid)
        except Exception:
            return None
        data = env.data or {}
        movie = data.get("movie") if isinstance(data, dict) else None
        if not isinstance(movie, dict):
            movie = data if isinstance(data, dict) else {}
        tags = movie.get("tags") or []
        if not tags_match_movie(tags, required_tags, match=match, approx=approx):
            return None
        tag_names = sorted(
            n for n in _movie_tag_names(tags) if not n.isdigit() and len(n) > 0
        )
        # prefer human names; if empty fall back to all
        if not tag_names:
            tag_names = sorted(_movie_tag_names(tags))
        matched_u: list[str] = []
        seen_m: set[str] = set()
        for req in required_tags:
            exp = {x.lower() for x in expand_tag_names([req], approx=approx)}
            for n in tag_names:
                if n.lower() in exp and n not in seen_m:
                    seen_m.add(n)
                    matched_u.append(n)
        return {
            "ranking": item.get("ranking")
            if item.get("ranking") is not None
            else movie.get("ranking"),
            "id": mid,
            "number": movie.get("number") or item.get("number"),
            "title": movie.get("title") or item.get("title"),
            "release_date": movie.get("release_date") or item.get("release_date"),
            "tags": tags,
            "matched_tags": matched_u,
            "score": movie.get("score"),
            "has_cnsub": movie.get("has_cnsub") or item.get("has_cnsub"),
            "magnets_count": movie.get("magnets_count") or item.get("magnets_count"),
        }

    workers = max(1, workers)
    hits: list[dict[str, Any]] = []
    if workers == 1 or len(tops) == 1:
        for item in tops:
            row = _detail(item)
            if row:
                hits.append(row)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_detail, item) for item in tops]
            for fut in as_completed(futs):
                row = fut.result()
                if row:
                    hits.append(row)
    hits.sort(key=lambda m: (m.get("ranking") is None, m.get("ranking") or 10**9))
    return hits


def run_works(
    client: JavdbClient,
    resolver: Resolver,
    q: WorksQuery,
    meta_out: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    main = list(q.main)
    if q.single and "s" not in main:
        main.append("s")
    main = normalize_main(main)
    unknown_tags: list[str] = []
    tag_ids = (
        resolver.tags(q.tags, q.zone, strict=False, missing_out=unknown_tags)
        if q.tags
        else []
    )
    if meta_out is not None and unknown_tags:
        meta_out["unknown_tags"] = unknown_tags
    filter_by_tags = ",".join(tag_ids)

    # resolve excludes to ids where possible
    exclude_actor_ids: set[str] = set()
    for ref in q.exclude_actors:
        try:
            exclude_actor_ids.add(resolver.entity("actor", ref, q.zone))
        except Exception:
            exclude_actor_ids.add(ref)
    exclude_tag_ids: set[str] = set()
    if q.exclude_tags:
        try:
            exclude_tag_ids.update(resolver.tags(q.exclude_tags, q.zone))
        except Exception:
            exclude_tag_ids.update(q.exclude_tags)

    # co-star: ≥2 actors → intersect filmographies
    if q.co_star and len(q.actors) >= 2:
        lists: list[list[dict[str, Any]]] = []
        for ref in q.actors:
            eid = resolver.entity("actor", ref, q.zone)
            lists.append(
                _fetch_entity_movies(
                    client,
                    "actor",
                    eid,
                    q,
                    main,
                    filter_by_tags,
                    force_all=True,
                )
            )
        movies = _intersect_by_id(lists)
    else:
        entity: tuple[str, str] | None = None
        if q.list_id:
            entity = (
                "list",
                resolver.entity("list", q.list_id, q.zone)
                if not _looks_id(q.list_id)
                else q.list_id,
            )
        elif q.director:
            entity = ("director", resolver.entity("director", q.director, q.zone))
        elif q.maker:
            entity = ("maker", resolver.entity("maker", q.maker, q.zone))
        elif q.code:
            entity = ("code", resolver.entity("code", q.code, q.zone))
        elif q.series:
            entity = ("series", resolver.entity("series", q.series, q.zone))
        elif q.actors:
            entity = ("actor", resolver.entity("actor", q.actors[0], q.zone))

        if entity:
            kind, eid = entity
            if entity[0] != "list" and tag_ids:
                filter_by_tags = ",".join(tag_ids)
            movies = _fetch_entity_movies(
                client, kind, eid, q, main, filter_by_tags if entity else ""
            )
        else:
            mask = build_tag_filter(
                q.zone, main or None, tag_ids or None, q.year, q.month
            )
            pages = q.max_pages if q.all_pages else 1
            movies = []
            seen: set[str] = set()
            page = q.page
            for _ in range(pages):
                env = client.movies_tags(
                    filter_by=mask,
                    filter_by_tags="",
                    sort_by=q.sort,
                    order_by=q.order,
                    page=page,
                    limit=q.limit,
                )
                batch = _movies_from_env(env.data)
                if not batch:
                    break
                for m in batch:
                    mid = str(m.get("id") or "")
                    if mid and mid in seen:
                        continue
                    if mid:
                        seen.add(mid)
                    movies.append(m)
                if not q.all_pages:
                    break
                if len(batch) < q.limit:
                    break
                page += 1

    movies = _apply_since(movies, q.since)
    movies = _apply_excludes(
        movies,
        exclude_actor_ids=exclude_actor_ids,
        exclude_tag_ids=exclude_tag_ids,
    )

    if q.top_year is not None:
        top_movies = fetch_top_movies(client, year=q.top_year)
        tops = {str(m.get("id") or "") for m in top_movies if m.get("id")}
        if meta_out is not None:
            meta_out["pool_before_top"] = len(movies)
            meta_out["top_count"] = len(tops)
        movies = [m for m in movies if str(m.get("id") or "") in tops]
        if meta_out is not None:
            meta_out["count_after_top"] = len(movies)

    if q.solo_strict:
        movies = _solo_strict_filter(client, movies)

    if q.owned_mode and q.owned_numbers is not None:
        from moviedb.db import filter_owned

        movies = filter_owned(movies, q.owned_numbers, mode=q.owned_mode)

    if q.random_n is not None and q.random_n > 0 and movies:
        k = min(q.random_n, len(movies))
        movies = random.sample(movies, k)

    if meta_out is not None:
        meta_out.setdefault("count", len(movies))
        meta_out["count"] = len(movies)

    return movies


def _looks_id(ref: str) -> bool:
    r = ref.strip()
    return bool(r) and "-" not in r and " " not in r and len(r) <= 12
