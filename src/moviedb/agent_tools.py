"""Closed tool catalog for the web agent. Handlers return ToolResult."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from moviedb.agent_files import (
    CATALOG_TOOLS,
    WRITE_TOOLS,
    list_skills,
    load_memory,
    load_skill,
    save_memory,
)
from moviedb.contract import (
    CODE_NOT_FOUND,
    CODE_VALIDATION,
    ToolResult,
    fail_result,
    from_exception,
    ok_result,
    slim_movie,
)
from moviedb.works import WorksQuery

LIST_CAP = 20
SUMMARY_CAP = 400
REVIEW_BODY_CAP = 240


@dataclass
class ToolContext:
    client: Any
    home: Path | None
    agent_id: str
    cards: list[dict[str, Any]] = field(default_factory=list)


def _movies_of(data: Any) -> list[dict[str, Any]]:
    if not data:
        return []
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("movies", "items"):
            v = data.get(key)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


def _actors_of(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        v = data.get("actors")
        if isinstance(v, list):
            return [x for x in v if isinstance(x, dict)]
    return []


def slim_actor(a: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": a.get("id"),
        "name": a.get("name") or a.get("name_zht"),
        "name_zht": a.get("name_zht"),
        "other_name": a.get("other_name"),
        "videos_count": a.get("videos_count"),
        "type": a.get("type"),
        "avatar_url": a.get("avatar_url") or a.get("image"),
    }


def slim_movie_detail(movie: dict[str, Any]) -> dict[str, Any]:
    tags = []
    raw_tags = movie.get("tags") or []
    if isinstance(raw_tags, list):
        for t in raw_tags:
            if isinstance(t, dict):
                tags.append(t.get("name") or t.get("id"))
            elif t:
                tags.append(str(t))
    summary = str(movie.get("summary") or movie.get("origin_title") or "")
    return {
        "id": movie.get("id"),
        "number": movie.get("number"),
        "title": movie.get("title") or movie.get("name"),
        "release_date": str(movie.get("release_date") or "")[:10] or None,
        "score": movie.get("score") or movie.get("rating"),
        "tags": tags[:24],
        "reviews_count": movie.get("reviews_count"),
        "want_watch_count": movie.get("want_watch_count"),
        "watched_count": movie.get("watched_count"),
        "magnets_count": movie.get("magnets_count"),
        "has_cnsub": movie.get("has_cnsub"),
        "summary": summary[:SUMMARY_CAP],
        "cover_url": movie.get("cover_url") or movie.get("big_cover_url"),
        "thumb_url": movie.get("thumb_url") or movie.get("cover_url"),
    }


def slim_review(r: dict[str, Any]) -> dict[str, Any]:
    body = str(r.get("content") or r.get("comment") or "")
    return {
        "score": r.get("score"),
        "likes": r.get("likes_count") or r.get("likes"),
        "body": body[:REVIEW_BODY_CAP],
    }


def _envelope_data(env: Any) -> Any:
    if env is None:
        return None
    if hasattr(env, "data"):
        return env.data
    if isinstance(env, dict):
        return env.get("data", env)
    return env


def handle_search(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    q = str(args.get("q") or "").strip()
    if not q:
        return fail_result("search", CODE_VALIDATION, "q required")
    try:
        env = ctx.client.search(
            q,
            page=int(args.get("page") or 1),
            type_=args.get("type") or None,
            zone=args.get("zone") or None,
            limit=int(args.get("limit") or LIST_CAP),
        )
        data = _envelope_data(env) or {}
        movies = [slim_movie(m) for m in _movies_of(data)[:LIST_CAP]]
        actors = [slim_actor(a) for a in _actors_of(data)[:LIST_CAP]]
        out: dict[str, Any] = {"movies": movies, "actors": actors, "count": len(movies) + len(actors)}
        if isinstance(data, dict) and data.get("current_page") is not None:
            out["page"] = data.get("current_page")
        return ok_result("search", out, meta={"truncated": False})
    except Exception as e:
        return from_exception("search", e)


def handle_works(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from moviedb import services

    actors = args.get("actors") or args.get("actor") or []
    if isinstance(actors, str):
        actors = [actors]
    tags = args.get("tags") or args.get("tag") or []
    if isinstance(tags, str):
        tags = [tags]
    q = WorksQuery(
        actors=[str(x) for x in actors if x],
        tags=[str(x) for x in tags if x],
        zone=str(args.get("zone") or "censored"),
        sort=str(args.get("sort") or "release"),
        order=str(args.get("order") or "desc"),
        page=int(args.get("page") or 1),
        limit=min(LIST_CAP, int(args.get("limit") or LIST_CAP)),
        single=bool(args.get("single") or False),
        list_id=args.get("list") or None,
    )
    return services.works_list(ctx.client, q)


def handle_movie_get(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from moviedb import services

    ref = str(args.get("ref") or "").strip()
    if not ref:
        return fail_result("movie.get", CODE_VALIDATION, "ref required")
    result = services.movie_get(ctx.client, ref)
    if not result.ok:
        return result
    movie = (result.data or {}).get("movie") or {}
    return ok_result(
        "movie.get",
        {"movie": slim_movie_detail(movie), "id": movie.get("id"), "number": movie.get("number")},
        meta=result.meta,
    )


def handle_movie_reviews(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from moviedb.resolve import Resolver

    ref = str(args.get("ref") or "").strip()
    if not ref:
        return fail_result("movie.reviews", CODE_VALIDATION, "ref required")
    try:
        mid = Resolver(ctx.client).movie(ref)
        env = ctx.client.reviews(mid, page=int(args.get("page") or 1))
        data = _envelope_data(env) or {}
        raw = []
        if isinstance(data, dict):
            raw = data.get("reviews") or []
        reviews = [slim_review(r) for r in raw if isinstance(r, dict)]
        return ok_result(
            "movie.reviews",
            {"reviews": reviews, "count": len(reviews), "id": mid},
        )
    except Exception as e:
        return from_exception("movie.reviews", e)


def handle_movie_magnets(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from moviedb import services

    ref = str(args.get("ref") or "").strip()
    if not ref:
        return fail_result("movie.magnets", CODE_VALIDATION, "ref required")
    return services.movie_magnets(
        ctx.client,
        ref,
        best=bool(args.get("best") or False),
        cnsub=bool(args.get("cnsub") or False),
        hd=bool(args.get("hd") or False),
    )


def handle_actor_get(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from moviedb.resolve import Resolver

    ref = str(args.get("ref") or "").strip()
    if not ref:
        return fail_result("actor.get", CODE_VALIDATION, "ref required")
    zone = str(args.get("zone") or "censored")
    try:
        aid = Resolver(ctx.client).entity("actor", ref, zone=zone)
        env = ctx.client.actor(aid)
        data = _envelope_data(env) or {}
        actor = data.get("actor") if isinstance(data, dict) else None
        if not isinstance(actor, dict):
            actor = data if isinstance(data, dict) else {}
        if not actor.get("id") and not actor.get("name"):
            return fail_result("actor.get", CODE_NOT_FOUND, f"no actor for {ref!r}")
        return ok_result(
            "actor.get",
            {
                "actor": slim_actor(actor),
                "id": actor.get("id") or aid,
                "tags": data.get("tags") if isinstance(data, dict) else None,
            },
        )
    except Exception as e:
        return from_exception("actor.get", e)


def handle_tag_search(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from moviedb import services
    from moviedb.db import connect

    tags = args.get("tags") or args.get("tag") or []
    if isinstance(tags, str):
        tags = [tags]
    return services.tag_search(
        connect(),
        [str(t) for t in tags],
        mode=str(args.get("match") or "all"),
        limit=min(LIST_CAP, int(args.get("limit") or LIST_CAP)),
    )


def handle_rank_movies(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    try:
        env = ctx.client.rankings(
            type_=str(args.get("type") or "censored"),
            period=str(args.get("period") or "daily"),
        )
        data = _envelope_data(env) or {}
        movies = [slim_movie(m) for m in _movies_of(data)[:LIST_CAP]]
        return ok_result("rank.movies", {"movies": movies, "count": len(movies)})
    except Exception as e:
        return from_exception("rank.movies", e)


def handle_top_list(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from moviedb import services

    year = args.get("year")
    return services.top_list(
        ctx.client,
        year=year,
        page=int(args.get("page") or 1),
        all_pages=bool(args.get("all") or False),
        require_auth=True,
    )


def handle_favorites_index(_args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from moviedb import services

    return services.favorites_index(ctx.client)


def handle_queue_list(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from moviedb import services

    return services.queue_list(
        ctx.client,
        status=str(args.get("status") or "want_watch"),
        page=int(args.get("page") or 1),
        require_auth=True,
    )


def handle_show_cards(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    kind = str(args.get("kind") or "movies")
    if kind not in {"movies", "actors"}:
        kind = "movies"
    items = args.get("items") or []
    if not isinstance(items, list):
        items = []
    if kind == "actors":
        slim = [slim_actor(x) for x in items if isinstance(x, dict)][:LIST_CAP]
    else:
        slim = [slim_movie(x) for x in items if isinstance(x, dict)][:LIST_CAP]
    payload = {"kind": kind, "items": slim}
    ctx.cards.append(payload)
    return ok_result("show_cards", payload, meta={"count": len(slim)})


def handle_skill_list(_args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    if ctx.home is None:
        return ok_result("skill.list", {"skills": []})
    return ok_result("skill.list", {"skills": list_skills(ctx.home)})


def handle_skill_read(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    name = str(args.get("name") or "").strip()
    if not name or ctx.home is None:
        return fail_result("skill.read", CODE_VALIDATION, "name required")
    try:
        return ok_result("skill.read", load_skill(ctx.home, name))
    except FileNotFoundError:
        return fail_result("skill.read", CODE_NOT_FOUND, f"no skill {name!r}")


def handle_memory_read(_args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    if ctx.home is None:
        return ok_result("memory.read", {"text": ""})
    return ok_result("memory.read", {"text": load_memory(ctx.home, ctx.agent_id)})


def handle_memory_append(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    note = str(args.get("text") or "").strip()
    if not note or ctx.home is None:
        return fail_result("memory.append", CODE_VALIDATION, "text required")
    prev = load_memory(ctx.home, ctx.agent_id)
    text = (prev.rstrip() + "\n\n" + note + "\n") if prev.strip() else (note + "\n")
    save_memory(ctx.home, ctx.agent_id, text)
    return ok_result("memory.append", {"text": text})


def handle_write_stub(name: str) -> Callable[[dict[str, Any], ToolContext], ToolResult]:
    def _fn(_args: dict[str, Any], _ctx: ToolContext) -> ToolResult:
        return fail_result(name, CODE_VALIDATION, f"{name} is P1 (not enabled)")

    return _fn


_HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], ToolResult]] = {
    "search": handle_search,
    "works": handle_works,
    "movie_get": handle_movie_get,
    "movie_reviews": handle_movie_reviews,
    "movie_magnets": handle_movie_magnets,
    "actor_get": handle_actor_get,
    "tag_search": handle_tag_search,
    "rank_movies": handle_rank_movies,
    "top_list": handle_top_list,
    "favorites_index": handle_favorites_index,
    "queue_list": handle_queue_list,
    "show_cards": handle_show_cards,
    "skill_list": handle_skill_list,
    "skill_read": handle_skill_read,
    "memory_read": handle_memory_read,
    "memory_append": handle_memory_append,
    "queue_add": handle_write_stub("queue_add"),
    "actor_collect": handle_write_stub("actor_collect"),
}

_DESCRIPTIONS: dict[str, str] = {
    "search": "Search movies or actors by keyword / number / name.",
    "works": "List works for actor/tag/list with zone/sort/page.",
    "movie_get": "Get slim movie detail by number or id.",
    "movie_reviews": "Get slim user reviews for a movie.",
    "movie_magnets": "List magnets for a movie.",
    "actor_get": "Resolve and get an actor.",
    "tag_search": "Search local tag index.",
    "rank_movies": "Daily/weekly/monthly rankings.",
    "top_list": "Official TOP list.",
    "favorites_index": "Collected actors and lists.",
    "queue_list": "Want-watch / watched queue.",
    "show_cards": "Push movies or actors to the web wall.",
    "skill_list": "List local skill names and descriptions.",
    "skill_read": "Read a local skill body.",
    "memory_read": "Read this agent's memory file.",
    "memory_append": "Append a note to this agent's memory.",
    "queue_add": "Add movie to want-watch (write).",
    "actor_collect": "Collect or uncollect an actor (write).",
}

_PARAMS: dict[str, dict[str, Any]] = {
    "search": {
        "type": "object",
        "properties": {
            "q": {"type": "string"},
            "type": {"type": "string", "description": "movie|actor|..."},
            "zone": {"type": "string"},
            "page": {"type": "integer"},
            "limit": {"type": "integer"},
        },
        "required": ["q"],
    },
    "works": {
        "type": "object",
        "properties": {
            "actors": {"type": "array", "items": {"type": "string"}},
            "tags": {"type": "array", "items": {"type": "string"}},
            "list": {"type": "string"},
            "zone": {"type": "string"},
            "sort": {"type": "string"},
            "order": {"type": "string"},
            "page": {"type": "integer"},
            "limit": {"type": "integer"},
            "single": {"type": "boolean"},
        },
    },
    "movie_get": {
        "type": "object",
        "properties": {"ref": {"type": "string"}},
        "required": ["ref"],
    },
    "movie_reviews": {
        "type": "object",
        "properties": {
            "ref": {"type": "string"},
            "page": {"type": "integer"},
        },
        "required": ["ref"],
    },
    "movie_magnets": {
        "type": "object",
        "properties": {
            "ref": {"type": "string"},
            "best": {"type": "boolean"},
        },
        "required": ["ref"],
    },
    "actor_get": {
        "type": "object",
        "properties": {
            "ref": {"type": "string"},
            "zone": {"type": "string"},
        },
        "required": ["ref"],
    },
    "tag_search": {
        "type": "object",
        "properties": {
            "tags": {"type": "array", "items": {"type": "string"}},
            "match": {"type": "string"},
            "limit": {"type": "integer"},
        },
        "required": ["tags"],
    },
    "rank_movies": {
        "type": "object",
        "properties": {
            "type": {"type": "string"},
            "period": {"type": "string"},
        },
    },
    "top_list": {
        "type": "object",
        "properties": {
            "year": {"type": "string"},
            "page": {"type": "integer"},
            "all": {"type": "boolean"},
        },
    },
    "favorites_index": {"type": "object", "properties": {}},
    "queue_list": {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "page": {"type": "integer"},
        },
    },
    "show_cards": {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["movies", "actors"]},
            "items": {"type": "array", "items": {"type": "object"}},
        },
        "required": ["items"],
    },
    "skill_list": {"type": "object", "properties": {}},
    "skill_read": {
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "required": ["name"],
    },
    "memory_read": {"type": "object", "properties": {}},
    "memory_append": {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    },
    "queue_add": {
        "type": "object",
        "properties": {
            "ref": {"type": "string"},
            "confirm": {"type": "boolean"},
        },
        "required": ["ref"],
    },
    "actor_collect": {
        "type": "object",
        "properties": {
            "ref": {"type": "string"},
            "action": {"type": "string"},
            "confirm": {"type": "boolean"},
        },
        "required": ["ref"],
    },
}


def catalog_schemas() -> list[dict[str, Any]]:
    out = []
    for name in sorted(CATALOG_TOOLS):
        out.append(
            {
                "name": name,
                "description": _DESCRIPTIONS.get(name, name),
                "parameters": _PARAMS.get(name, {"type": "object", "properties": {}}),
                "write": name in WRITE_TOOLS,
            }
        )
    return out


def xai_function_tools(names: list[str]) -> list[dict[str, Any]]:
    by = {t["name"]: t for t in catalog_schemas()}
    tools = []
    for n in names:
        spec = by.get(n)
        if not spec:
            continue
        tools.append(
            {
                "type": "function",
                "name": spec["name"],
                "description": spec["description"],
                "parameters": spec["parameters"],
            }
        )
    return tools


def run_tool(name: str, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    fn = _HANDLERS.get(name)
    if not fn:
        return fail_result(name, CODE_VALIDATION, f"unknown tool {name!r}")
    if not isinstance(args, dict):
        args = {}
    return fn(args, ctx)


def summarize_tool(name: str, result: ToolResult) -> str:
    if not result.ok:
        err = (result.error or {}).get("message") or "failed"
        return str(err)[:80]
    data = result.data or {}
    if name == "show_cards":
        return f"{data.get('kind') or 'cards'} {len(data.get('items') or [])}"
    if isinstance(data, dict):
        if "count" in data:
            return f"{data.get('count')} hits"
        movies = data.get("movies")
        if isinstance(movies, list):
            return f"{len(movies)} hits"
        reviews = data.get("reviews")
        if isinstance(reviews, list):
            return f"{len(reviews)} reviews"
    return "ok"
