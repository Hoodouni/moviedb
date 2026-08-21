"""Thin service facade: one core for CLI --json (and future Web/agent).

Does not parse CLI flags; returns ToolResult only.
"""

from __future__ import annotations

from typing import Any

from moviedb.contract import (
    CODE_AUTH_REQUIRED,
    CODE_NOT_FOUND,
    CODE_VALIDATION,
    ToolResult,
    fail_result,
    from_exception,
    ok_result,
    slim_movie,
)
from moviedb.magnets import (
    filter_magnets,
    magnet_uri,
    magnets_from_data,
    pick_best_magnet,
)
from moviedb.resolve import Resolver
from moviedb.tag_canon import canonize_movie_tags, to_canon
from moviedb.works import WorksQuery, fetch_top_movies, run_works


def _movies_from_data(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [m for m in data if isinstance(m, dict)]
    if not isinstance(data, dict):
        return []
    for key in ("movies", "data", "review_movies"):
        v = data.get(key)
        if isinstance(v, list):
            return [m for m in v if isinstance(m, dict)]
    return []


def movie_get(
    client: Any,
    ref: str,
    *,
    cache: bool = False,
    include_magnets: bool = False,
) -> ToolResult:
    action = "movie.get"
    try:
        mid = Resolver(client).movie(ref)
        env = client.movie(mid)
        movie = None
        if isinstance(env.data, dict):
            movie = env.data.get("movie")
        if not isinstance(movie, dict):
            return fail_result(action, CODE_NOT_FOUND, f"no movie for {ref!r}")
        out = dict(movie)
        out["tags_canon"] = sorted(canonize_movie_tags(movie.get("tags")))
        if cache:
            from moviedb.db import cache_movie_detail, connect

            cache_movie_detail(connect(), out)
        magnets: list[dict[str, Any]] | None = None
        if include_magnets:
            menv = client.magnets(mid)
            magnets = magnets_from_data(menv.data)
            out["magnets"] = magnets
        return ok_result(
            action,
            {"movie": out, "id": out.get("id"), "number": out.get("number")},
            meta={
                "source": "remote",
                "cached": cache,
                "include_magnets": include_magnets,
                "magnets_count": len(magnets) if magnets is not None else None,
            },
        )
    except Exception as e:
        return from_exception(action, e)


def movie_related_lists(client: Any, ref: str) -> ToolResult:
    """JavDB 片单 (lists): title is ``name``. Movies are not embedded;
    browse via works list_id → filter_by ``{z}:l:{id}``.
    """
    action = "movie.lists"
    try:
        mid = Resolver(client).movie(ref)
        env = client.lists_related(mid)
        raw = env.data
        lists: list[dict[str, Any]] = []
        if isinstance(raw, dict) and isinstance(raw.get("lists"), list):
            lists = [x for x in raw["lists"] if isinstance(x, dict)]
        out = []
        for lst in lists:
            out.append(
                {
                    "id": lst.get("id"),
                    "name": lst.get("name") or lst.get("title"),
                    "description": lst.get("description"),
                    "movies_count": lst.get("movies_count"),
                    "views_count": lst.get("views_count"),
                    "collections_count": lst.get("collections_count"),
                }
            )
        return ok_result(
            action,
            {"lists": out, "count": len(out), "id": mid},
            meta={"source": "remote", "count": len(out)},
        )
    except Exception as e:
        return from_exception(action, e)


def movie_magnets(
    client: Any,
    ref: str,
    *,
    best: bool = False,
    cnsub: bool = False,
    hd: bool = False,
    min_size: int = 0,
) -> ToolResult:
    action = "movie.magnets"
    try:
        mid = Resolver(client).movie(ref)
        env = client.magnets(mid)
        magnets = magnets_from_data(env.data)
        magnets = filter_magnets(
            magnets, cnsub=cnsub, hd=hd, min_size=min_size
        )
        decorated: list[dict[str, Any]] = []
        for m in magnets:
            row = dict(m)
            uri = magnet_uri(row)
            if uri:
                row["magnet"] = uri
            decorated.append(row)
        data: dict[str, Any]
        if best:
            b = pick_best_magnet(decorated)
            data = {
                "magnet": b,
                "magnets": [b] if b else [],
                "count": 1 if b else 0,
                "id": mid,
            }
        else:
            data = {"magnets": decorated, "count": len(decorated), "id": mid}
        return ok_result(
            action,
            data,
            meta={
                "source": "remote",
                "best": best,
                "cnsub": cnsub,
                "hd": hd,
                "min_size": min_size,
            },
        )
    except Exception as e:
        return from_exception(action, e)


def works_list(
    client: Any,
    query: WorksQuery,
    *,
    filter_echo: dict[str, Any] | None = None,
) -> ToolResult:
    action = "works.list"
    try:
        resolver = Resolver(client)
        meta_out: dict[str, Any] = {}
        movies = run_works(client, resolver, query, meta_out=meta_out)
        slim = [slim_movie(m) for m in movies]
        data: dict[str, Any] = {
            "movies": slim,
            "count": len(slim),
            "filter": filter_echo or {},
        }
        for k in ("top_count", "pool_before_top", "count_after_top", "unknown_tags"):
            if k in meta_out:
                data[k] = meta_out[k]
        if meta_out.get("unknown_tags"):
            skipped = ", ".join(str(x) for x in meta_out["unknown_tags"])
            data.setdefault("empty_reason", []).append(
                f"tags not in this zone catalog (skipped): {skipped}"
            )
        if query.top_year is not None and not slim:
            reasons: list[str] = []
            pool = meta_out.get("pool_before_top")
            top_n = meta_out.get("top_count")
            if pool == 0:
                reasons.append("tag/entity pool empty before top intersect")
            elif top_n == 0:
                reasons.append("top list empty")
            elif pool and top_n and pool > 0 and top_n > 0:
                reasons.append(
                    f"pool∩top empty (pool={pool}, top={top_n}); "
                    "try: moviedb top filter -t … --approx"
                )
            if reasons:
                data.setdefault("empty_reason", []).extend(reasons)
        return ok_result(
            action,
            data,
            meta={
                "source": "remote",
                "page": query.page,
                "limit": query.limit,
                "count": len(slim),
                "zone": query.zone,
            },
        )
    except Exception as e:
        return from_exception(action, e)


def tag_search(
    conn: Any,
    tags: list[str],
    *,
    mode: str = "all",
    limit: int = 50,
) -> ToolResult:
    action = "tag.search"
    try:
        from moviedb.db import count_cached_movies, search_by_canons

        if not tags:
            return fail_result(
                action, CODE_VALIDATION, "need at least one tag"
            )
        mode_n = (mode or "all").lower()
        if mode_n not in ("all", "any"):
            return fail_result(
                action, CODE_VALIDATION, "--match must be all|any"
            )
        indexed = count_cached_movies(conn)
        hits = search_by_canons(conn, tags, mode=mode_n, limit=limit)
        canons = [to_canon(t) or t for t in tags]
        slim = [slim_movie(h) for h in hits]
        data: dict[str, Any] = {
            "movies": slim,
            "count": len(slim),
            "query": tags,
            "canons": canons,
            "mode": mode_n,
            "indexed": indexed,
        }
        if not slim:
            data["empty_reason"] = (
                ["local index empty; run: moviedb top index / movie cache"]
                if indexed == 0
                else [f"no cached movie has canons={canons} mode={mode_n}"]
            )
        return ok_result(
            action,
            data,
            meta={
                "source": "local",
                "count": len(slim),
                "indexed": indexed,
                "limit": limit,
            },
        )
    except Exception as e:
        return from_exception(action, e)


def _actors_from_data(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [a for a in data if isinstance(a, dict)]
    if not isinstance(data, dict):
        return []
    for key in ("actors", "collected_actors", "data"):
        v = data.get(key)
        if isinstance(v, list):
            return [a for a in v if isinstance(a, dict)]
    return []


def _lists_from_data(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if not isinstance(data, dict):
        return []
    for key in ("lists", "collected_lists", "data"):
        v = data.get(key)
        if isinstance(v, list):
            return [x for x in v if isinstance(x, dict)]
    return []


def favorites_index(client: Any, *, require_auth: bool = True) -> ToolResult:
    """Collected actors + own lists, kept as two groups (not merged movies)."""
    action = "favorites.index"
    try:
        if require_auth and not getattr(client, "token", None):
            return fail_result(
                action, CODE_AUTH_REQUIRED, "login required: moviedb login"
            )
        aenv = client.collected_actors(page=1)
        actors = []
        for a in _actors_from_data(aenv.data):
            if not a.get("id"):
                continue
            actors.append(
                {
                    "id": a.get("id"),
                    "name": a.get("name") or a.get("name_zht"),
                    "name_zht": a.get("name_zht"),
                    "other_name": a.get("other_name"),
                    "avatar_url": a.get("avatar_url"),
                    "type": a.get("type"),
                    "videos_count": a.get("videos_count"),
                    "uncensored": a.get("uncensored"),
                }
            )
        lists = []
        seen: set[str] = set()

        def _add_lists(raw: list[dict[str, Any]], origin: str) -> None:
            for lst in raw:
                lid = str(lst.get("id") or "")
                if not lid or lid in seen:
                    continue
                seen.add(lid)
                lists.append(
                    {
                        "id": lid,
                        "name": lst.get("name") or lst.get("title"),
                        "movies_count": lst.get("movies_count"),
                        "privacy": lst.get("privacy"),
                        "is_default": lst.get("is_default"),
                        "origin": origin,
                    }
                )

        try:
            _add_lists(_lists_from_data(client.lists_simple(page=1).data), "mine")
        except Exception:
            pass
        try:
            _add_lists(
                _lists_from_data(client.collected_lists(page=1).data),
                "collected",
            )
        except Exception:
            pass
        return ok_result(
            action,
            {
                "actors": actors,
                "lists": lists,
                "actor_count": len(actors),
                "list_count": len(lists),
            },
            meta={
                "source": "remote",
                "from": "collected_actors+lists/simple+collected_lists",
            },
        )
    except Exception as e:
        return from_exception(action, e)


def favorites_works(
    client: Any,
    *,
    zone: str = "censored",
    per_actor: int = 5,
    sort: str = "release",
    require_auth: bool = True,
) -> ToolResult:
    """Latest N titles per collected actor, merged by release date.

    Source: GET /users/collected_actors + per-actor /movies/tags mask.
    There is no dedicated JavDB "favorites works" endpoint.
    """
    action = "favorites.works"
    try:
        if require_auth and not getattr(client, "token", None):
            return fail_result(
                action, CODE_AUTH_REQUIRED, "login required: moviedb login"
            )
        env = client.collected_actors(page=1)
        actors = _actors_from_data(env.data)
        resolver = Resolver(client)
        merged: list[dict[str, Any]] = []
        seen: set[str] = set()
        for a in actors:
            aid = str(a.get("id") or "")
            if not aid:
                continue
            batch = run_works(
                client,
                resolver,
                WorksQuery(
                    actors=[aid],
                    zone=zone,
                    sort=sort,
                    order="desc",
                    limit=max(1, int(per_actor)),
                    page=1,
                ),
            )
            for m in batch:
                mid = str(m.get("id") or "")
                if mid and mid in seen:
                    continue
                if mid:
                    seen.add(mid)
                row = slim_movie(m)
                row["actor_id"] = aid
                row["actor_name"] = a.get("name") or a.get("name_zht")
                merged.append(row)
        merged.sort(
            key=lambda m: str(m.get("release_date") or ""),
            reverse=True,
        )
        actor_rows = [
            {
                "id": a.get("id"),
                "name": a.get("name") or a.get("name_zht"),
            }
            for a in actors
            if a.get("id")
        ]
        return ok_result(
            action,
            {
                "movies": merged,
                "count": len(merged),
                "actors": actor_rows,
                "actor_count": len(actor_rows),
                "per_actor": per_actor,
                "zone": zone,
            },
            meta={
                "source": "remote",
                "from": "collected_actors+movies/tags",
                "count": len(merged),
                "zone": zone,
            },
        )
    except Exception as e:
        return from_exception(action, e)


def queue_list(
    client: Any,
    *,
    status: str = "want_watch",
    page: int = 1,
    require_auth: bool = True,
) -> ToolResult:
    action = "queue.list"
    try:
        if require_auth and not getattr(client, "token", None):
            return fail_result(
                action, CODE_AUTH_REQUIRED, "login required: moviedb login"
            )
        env = client.review_movies(status=status, page=page)
        movies = _movies_from_data(env.data)
        items = []
        for m in movies:
            row = slim_movie(m)
            row["status"] = status
            items.append(row)
        return ok_result(
            action,
            {"items": items, "count": len(items), "status": status},
            meta={"source": "remote", "page": page, "count": len(items)},
        )
    except Exception as e:
        return from_exception(action, e)


def top_list(
    client: Any,
    *,
    year: str | int | None = None,
    page: int | None = None,
    all_pages: bool = False,
    require_auth: bool = True,
) -> ToolResult:
    """TOP list. page=None or all_pages → full paginated list via fetch_top_movies."""
    action = "top.list"
    try:
        if require_auth and not getattr(client, "token", None):
            return fail_result(
                action, CODE_AUTH_REQUIRED, "login required: moviedb login"
            )
        if all_pages or page is None:
            movies = fetch_top_movies(
                client, year=None if year in (None, "", "all") else str(year)
            )
            slim = [slim_movie(m) for m in movies]
            return ok_result(
                action,
                {"movies": slim, "count": len(slim), "year": year},
                meta={
                    "source": "remote",
                    "year": year,
                    "count": len(slim),
                    "pages": "all",
                },
            )
        env = client.movies_top(year=year, page=int(page))
        movies = _movies_from_data(env.data)
        slim = [slim_movie(m) for m in movies]
        return ok_result(
            action,
            {"movies": slim, "count": len(slim), "year": year},
            meta={
                "source": "remote",
                "year": year,
                "page": page,
                "count": len(slim),
            },
        )
    except Exception as e:
        return from_exception(action, e)
