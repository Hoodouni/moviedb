"""Read-only Web UI + JSON API for moviedb."""

from __future__ import annotations

import hashlib
import os
import secrets
import threading
import time
from pathlib import Path
from threading import Lock
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from moviedb import services
from moviedb.client import JavdbClient
from moviedb.contract import ToolResult, http_status
from moviedb.errors import MoviedbError
from moviedb.media import decode_image_payload, is_known_image
from moviedb.resolve import Resolver
from moviedb.session import load_auth
from moviedb.works import WorksQuery

STATIC_DIR = Path(__file__).resolve().parent / "static"
_IMG_CACHE_DIR = Path.home() / ".cache" / "moviedb" / "img"
_ALLOWED_IMG_HOST_SUFFIXES = (
    "spfcas.com",
    "javdb.com",
    "jdforrepam.com",
    "jdbstatic.com",
)


class TTLCache:
    """Thread-safe in-memory cache with TTL expiration."""

    def __init__(self, maxsize: int = 1000, default_ttl: float = 300.0):
        self.maxsize = maxsize
        self.default_ttl = default_ttl
        self._cache: dict[str, tuple[float, Any]] = {}
        self._lock = Lock()

    def get(self, key: str) -> Any | None:
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                return None
            expire_at, val = entry
            if time.monotonic() > expire_at:
                del self._cache[key]
                return None
            return val

    def set(self, key: str, val: Any, ttl: float | None = None) -> None:
        with self._lock:
            if len(self._cache) >= self.maxsize:
                now = time.monotonic()
                keys_to_del = [k for k, (exp, _) in self._cache.items() if now > exp]
                if len(keys_to_del) < max(1, self.maxsize // 5):
                    keys_to_del = list(self._cache.keys())[: max(1, self.maxsize // 5)]
                for k in keys_to_del:
                    self._cache.pop(k, None)
            exp = time.monotonic() + (ttl if ttl is not None else self.default_ttl)
            self._cache[key] = (exp, val)

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()


_CACHE = TTLCache(maxsize=1000, default_ttl=300.0)


def _client() -> JavdbClient:
    c = JavdbClient()
    st = load_auth()
    if st:
        c.set_token(st.token)
        if st.device_uuid:
            c.config.device_uuid = st.device_uuid
    return c


def create_app(
    *,
    ui_token: str | None = None,
    allow_open: bool = False,
    data_home: Path | None = None,
    grok_bin: str | None = None,
) -> FastAPI:
    token = (ui_token or os.environ.get("MOVIEDB_UI_TOKEN") or "").strip()
    app = FastAPI(title="moviedb", docs_url=None, redoc_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=500)
    from moviedb.agent_files import default_home

    app.state.data_home = Path(data_home) if data_home else default_home()
    app.state.grok_bin = grok_bin
    chat_sem = threading.Semaphore(2)

    @app.middleware("http")
    async def ui_auth(request: Request, call_next):  # type: ignore[no-untyped-def]
        path = request.url.path
        if path.startswith("/assets") or path in {"/", "/favicon.ico"}:
            # page load: token checked client-side via prompt + API; API always gated
            return await call_next(request)
        if not path.startswith("/api"):
            return await call_next(request)
        # health + image proxy: <img> cannot send X-UI-Token header.
        # /api/img is host-allowlisted and only re-encodes public CDN bytes.
        if path in {"/api/health", "/api/img"}:
            return await call_next(request)
        if not token:
            # no token configured: only loopback
            client_host = request.client.host if request.client else ""
            if client_host not in {"127.0.0.1", "::1", "localhost"} and not allow_open:
                return JSONResponse(
                    {"error": "MOVIEDB_UI_TOKEN required for non-local access"},
                    status_code=503,
                )
            return await call_next(request)
        got = (
            request.headers.get("x-ui-token")
            or request.query_params.get("ui_token")
            or request.cookies.get("ui_token")
            or ""
        )
        if not secrets.compare_digest(got, token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return await call_next(request)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        from moviedb.agent_runtime import dsh_status, grok_status

        st = load_auth()
        return {
            "ok": True,
            "javdb_login": bool(st and st.token),
            "username": st.username if st else None,
            "ui_token_required": bool(token),
            "grok": grok_status(getattr(app.state, "grok_bin", None))["ok"],
            "dsh": dsh_status()["ok"],
            "agent_backend": agent_backend_name(),
        }

    def agent_backend_name() -> str:
        """Which chat backend is active: dsh / openai (env-configured) / grok."""
        import os

        backend = (os.environ.get("MOVIEDB_AGENT_BACKEND") or "").strip().lower()
        if backend:
            return backend
        from moviedb.agent_runtime import dsh_status

        if dsh_status()["ok"]:
            return "dsh"
        if os.environ.get("MOVIEDB_OPENAI_BASE_URL") or os.environ.get(
            "MOVIEDB_OPENAI_API_KEY"
        ):
            return "openai"
        return "grok"

    def _err(e: Exception) -> JSONResponse:
        if isinstance(e, MoviedbError):
            return JSONResponse({"error": str(e)}, status_code=400)
        return JSONResponse({"error": str(e)}, status_code=500)

    def _tool(result: ToolResult) -> JSONResponse:
        return JSONResponse(result.to_dict(), status_code=http_status(result))

    @app.get("/api/search")
    def api_search(
        q: str = Query(..., min_length=1),
        type_: str | None = Query(None, alias="type"),
        zone: str | None = None,
        page: int = 1,
        limit: int | None = 20,
        nocache: bool = False,
    ) -> Any:
        ck = f"search:{q}:{type_}:{zone}:{page}:{limit}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return hit
        try:
            with _client() as c:
                env = c.search(q, page=page, type_=type_, zone=zone, limit=limit)
                data = env.data or {}
                _CACHE.set(ck, data, ttl=300.0)
                return data
        except Exception as e:
            return _err(e)

    @app.get("/api/works")
    def api_works(
        actor: list[str] | None = Query(None),
        tag: list[str] | None = Query(None),
        list_id: str | None = Query(None, alias="list"),
        maker: str | None = None,
        director: str | None = None,
        series: str | None = None,
        code: str | None = None,
        single: bool = False,
        zone: str = "censored",
        sort: str = "release",
        order: str = "desc",
        page: int = 1,
        limit: int = 20,
        year: str = "",
        since: str = "",
        nocache: bool = False,
    ) -> Any:
        ck = f"works:{sorted(actor or [])}:{sorted(tag or [])}:{list_id}:{maker}:{director}:{series}:{code}:{single}:{zone}:{sort}:{order}:{page}:{limit}:{year}:{since}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return _tool(hit)
        q = WorksQuery(
            actors=list(actor or []),
            tags=list(tag or []),
            list_id=list_id,
            maker=maker,
            director=director,
            series=series,
            code=code,
            single=single,
            zone=zone,
            sort=sort,
            order=order,
            page=page,
            limit=limit,
            year=year,
            since=since,
            main=["s"] if single else [],
        )
        filter_echo = {
            "actors": q.actors,
            "tags": q.tags,
            "list": q.list_id,
            "maker": q.maker,
            "director": q.director,
            "series": q.series,
            "code": q.code,
            "main": q.main,
            "zone": q.zone,
            "year": q.year or None,
            "sort": q.sort,
            "order": q.order,
            "since": q.since or None,
        }
        try:
            with _client() as c:
                res = services.works_list(c, q, filter_echo=filter_echo)
                if res.ok:
                    _CACHE.set(ck, res, ttl=300.0)
                return _tool(res)
        except Exception as e:
            return _err(e)

    @app.get("/api/movie/{ref}")
    def api_movie(ref: str, magnets: bool = False, nocache: bool = False) -> Any:
        ck = f"movie:{ref}:{magnets}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return _tool(hit)
        try:
            with _client() as c:
                res = services.movie_get(c, ref, include_magnets=magnets)
                if res.ok:
                    _CACHE.set(ck, res, ttl=1800.0)
                return _tool(res)
        except Exception as e:
            return _err(e)

    @app.get("/api/maker/{ref}")
    def api_maker(
        ref: str,
        zone: str = "censored",
        nocache: bool = False,
    ) -> Any:
        """Maker detail."""
        ck = f"maker:{ref}:{zone}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return hit
        try:
            with _client() as c:
                r = Resolver(c)
                mid = r.entity("maker", ref, zone=zone)
                env = c.search(ref, type_="maker", zone=zone)
                makers = (env.data or {}).get("makers", []) if isinstance(env.data, dict) else []
                maker_info = next((m for m in makers if str(m.get("id")) == mid), None)
                if not maker_info and makers:
                    maker_info = makers[0]
                if not maker_info:
                    maker_info = {"id": mid, "name": ref}
                data = {"maker": maker_info}
                _CACHE.set(ck, data, ttl=1800.0)
                return data
        except Exception as e:
            return _err(e)

    @app.get("/api/actor/{ref}")
    def api_actor(
        ref: str,
        zone: str = "censored",
        enrich: bool = True,
        nocache: bool = False,
    ) -> Any:
        """Actor detail + optional Gfriends HD avatar."""
        ck = f"actor:{ref}:{zone}:{enrich}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return hit
        try:
            with _client() as c:
                r = Resolver(c)
                aid = r.entity("actor", ref, zone=zone)
                env = c.actor(aid)
                data = env.data or {}
                actor = data.get("actor") if isinstance(data, dict) else None
                if not isinstance(actor, dict):
                    actor = data if isinstance(data, dict) else {}
                out: dict[str, Any] = {
                    "actor": actor,
                    "has_collected": (
                        data.get("has_collected") if isinstance(data, dict) else None
                    ),
                    "tags": data.get("tags") if isinstance(data, dict) else None,
                    "filter_tags": (
                        data.get("filter_tags") if isinstance(data, dict) else None
                    ),
                    "share_info": (
                        data.get("share_info") if isinstance(data, dict) else None
                    ),
                    "gfriends": None,
                }
                if enrich and isinstance(actor, dict):
                    names = [
                        str(actor.get("name") or ""),
                        str(actor.get("name_zht") or ""),
                        str(actor.get("name_en") or ""),
                    ]
                    other = str(actor.get("other_name") or "")
                    if other:
                        for p in other.replace("，", ",").split(","):
                            names.append(p.strip())
                    names = [n for n in names if n]
                    try:
                        from moviedb.gfriends import GfriendsResolver

                        hit = GfriendsResolver().resolve(names)
                        out["gfriends"] = hit
                    except Exception as ge:  # noqa: BLE001
                        out["gfriends"] = {"error": str(ge)}
                _CACHE.set(ck, out, ttl=1800.0)
                return out
        except Exception as e:
            return _err(e)

    @app.get("/api/movie/{ref}/lists")
    def api_movie_lists(ref: str, nocache: bool = False) -> Any:
        ck = f"movie_lists:{ref}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return _tool(hit)
        try:
            with _client() as c:
                res = services.movie_related_lists(c, ref)
                if res.ok:
                    _CACHE.set(ck, res, ttl=1800.0)
                return _tool(res)
        except Exception as e:
            return _err(e)

    @app.get("/api/movie/{ref}/reviews")
    def api_reviews(ref: str, page: int = 1, nocache: bool = False) -> Any:
        ck = f"reviews:{ref}:{page}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return hit
        try:
            with _client() as c:
                mid = Resolver(c).movie(ref)
                env = c.reviews(mid, page=page)
                data = env.data or {}
                reviews = []
                if isinstance(data, dict):
                    reviews = data.get("reviews") or []
                res = {
                    "movie_id": mid,
                    "page": page,
                    "reviews": reviews if isinstance(reviews, list) else [],
                    "raw": data,
                }
                _CACHE.set(ck, res, ttl=600.0)
                return res
        except Exception as e:
            return _err(e)

    @app.get("/api/movie/{ref}/sources")
    def api_play_sources(ref: str, nocache: bool = False) -> Any:
        """External watch-page candidates (Jable / NJAV / MissAV / SupJAV)."""
        ck = f"play_sources:{ref}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return hit
        try:
            from moviedb.play_sources import is_uncensored_number, resolve_play_sources

            with _client() as c:
                mid = Resolver(c).movie(ref)
                env = c.movie(mid)
                movie = (
                    (env.data or {}).get("movie")
                    if isinstance(env.data, dict)
                    else {}
                )
                if not isinstance(movie, dict):
                    movie = {}
                number = str(movie.get("number") or ref)
            mt = movie.get("movie_type")
            uncen = is_uncensored_number(number) or mt in {
                1,
                "1",
                "uncensored",
                3,
                "3",
                "fc2",
            }
            hit = resolve_play_sources(number, uncensored=uncen)
            hit["movie_id"] = mid
            _CACHE.set(ck, hit, ttl=1800.0)
            return hit
        except Exception as e:
            return _err(e)

    @app.get("/api/movie/{ref}/missav")
    def api_missav(ref: str, resolve: bool = True, nocache: bool = False) -> Any:
        """External MissAV play link candidates (not hosted by us)."""
        ck = f"missav:{ref}:{resolve}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return hit
        try:
            from moviedb.missav import missav_candidates, number_slug, resolve_missav_url

            with _client() as c:
                mid = Resolver(c).movie(ref)
                env = c.movie(mid)
                movie = (env.data or {}).get("movie") if isinstance(env.data, dict) else {}
                if not isinstance(movie, dict):
                    movie = {}
                number = str(movie.get("number") or ref)
            if resolve:
                hit = resolve_missav_url(number)
            else:
                cands = missav_candidates(number)
                hit = {
                    "ok": False,
                    "url": cands[0] if cands else "",
                    "slug": number_slug(number),
                    "candidates": cands,
                    "tried": [],
                }
            hit["movie_id"] = mid
            hit["number"] = number
            _CACHE.set(ck, hit, ttl=1800.0)
            return hit
        except Exception as e:
            return _err(e)

    @app.get("/api/movie/{ref}/magnets")
    def api_magnets(
        ref: str,
        best: bool = False,
        cnsub: bool = False,
        hd: bool = False,
        min_size: int = 0,
        nocache: bool = False,
    ) -> Any:
        ck = f"magnets:{ref}:{best}:{cnsub}:{hd}:{min_size}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return _tool(hit)
        try:
            with _client() as c:
                res = services.movie_magnets(
                    c, ref, best=best, cnsub=cnsub, hd=hd, min_size=min_size
                )
                if res.ok:
                    _CACHE.set(ck, res, ttl=600.0)
                return _tool(res)
        except Exception as e:
            return _err(e)

    @app.get("/api/tag/search")
    def api_tag_search(
        t: list[str] | None = Query(None),
        tag: list[str] | None = Query(None),
        match: str = "all",
        limit: int = 50,
        nocache: bool = False,
    ) -> Any:
        tags = list(t or []) + list(tag or [])
        ck = f"tag_search:{sorted(tags)}:{match}:{limit}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return _tool(hit)
        try:
            from moviedb.db import connect

            res = services.tag_search(connect(), tags, mode=match, limit=limit)
            if res.ok:
                _CACHE.set(ck, res, ttl=1800.0)
            return _tool(res)
        except Exception as e:
            return _err(e)

    @app.get("/api/tags/catalog")
    def api_tags_catalog(zone: str = "censored", nocache: bool = False) -> Any:
        """Structured tag taxonomy tree grouped by categories for specified zone."""
        ck = f"tags_catalog:{zone}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return hit
        try:
            from moviedb.filters import parse_zone
            from moviedb.tags_cache import load_tags_doc

            doc = load_tags_doc()
            zd = str(parse_zone(zone))
            block = doc.get(zd) or {}
            cats = block.get("tags") if isinstance(block, dict) else []
            data = {"zone": zone, "categories": cats if isinstance(cats, list) else []}
            _CACHE.set(ck, data, ttl=7200.0)
            return data
        except Exception as e:
            return _err(e)

    @app.get("/api/top")
    def api_top(
        year: str | None = None,
        page: int = 1,
        all_pages: bool = Query(False, alias="all"),
        nocache: bool = False,
    ) -> Any:
        ck = f"top:{year}:{page}:{all_pages}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return _tool(hit)
        try:
            with _client() as c:
                res = services.top_list(
                    c,
                    year=year,
                    page=None if all_pages else page,
                    all_pages=all_pages,
                    require_auth=True,
                )
                if res.ok:
                    _CACHE.set(ck, res, ttl=1800.0 if all_pages else 900.0)
                return _tool(res)
        except Exception as e:
            return _err(e)

    @app.get("/api/rank/movies")
    def api_rank_movies(
        type_: str = Query("censored", alias="type"),
        period: str = "daily",
        nocache: bool = False,
    ) -> Any:
        ck = f"rank_movies:{type_}:{period}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return hit
        try:
            with _client() as c:
                env = c.rankings(type_=type_, period=period)
                data = env.data or {}
                _CACHE.set(ck, data, ttl=900.0)
                return data
        except Exception as e:
            return _err(e)

    @app.get("/api/rank/actors")
    def api_rank_actors(period: str = "daily", nocache: bool = False) -> Any:
        ck = f"rank_actors:{period}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return hit
        try:
            with _client() as c:
                env = c.ranking_actors(period)
                data = env.data or {}
                _CACHE.set(ck, data, ttl=900.0)
                return data
        except Exception as e:
            return _err(e)

    @app.get("/api/favorites")
    def api_favorites(nocache: bool = False) -> Any:
        ck = "favorites:index"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return _tool(hit)
        try:
            with _client() as c:
                res = services.favorites_index(c)
                if res.ok:
                    _CACHE.set(ck, res, ttl=300.0)
                return _tool(res)
        except Exception as e:
            return _err(e)

    @app.get("/api/favorites/works")
    def api_favorites_works(
        zone: str = "censored",
        per_actor: int = 5,
        sort: str = "release",
        nocache: bool = False,
    ) -> Any:
        ck = f"favorites_works:{zone}:{per_actor}:{sort}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return _tool(hit)
        try:
            with _client() as c:
                res = services.favorites_works(
                    c, zone=zone, per_actor=per_actor, sort=sort
                )
                if res.ok:
                    _CACHE.set(ck, res, ttl=300.0)
                return _tool(res)
        except Exception as e:
            return _err(e)

    @app.get("/api/queue")
    def api_queue(status: str = "want_watch", page: int = 1, nocache: bool = False) -> Any:
        ck = f"queue:{status}:{page}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return _tool(hit)
        try:
            with _client() as c:
                res = services.queue_list(
                    c, status=status, page=page, require_auth=True
                )
                if res.ok:
                    _CACHE.set(ck, res, ttl=300.0)
                return _tool(res)
        except Exception as e:
            return _err(e)

    @app.get("/api/history")
    def api_history(page: int = 1, nocache: bool = False) -> Any:
        ck = f"history:{page}"
        if not nocache:
            hit = _CACHE.get(ck)
            if hit is not None:
                return hit
        try:
            with _client() as c:
                if not c.token:
                    raise HTTPException(401, "javdb login required: moviedb login")
                env = c.recent_viewed(page=page)
                data = env.data or {}
                _CACHE.set(ck, data, ttl=180.0)
                return data
        except HTTPException:
            raise
        except Exception as e:
            return _err(e)

    @app.get("/api/img")
    def api_img(u: str = Query(..., min_length=8)) -> Response:
        """Proxy CDN images and XOR-decode to real JPEG/PNG for browsers."""
        try:
            parsed = urlparse(u)
        except Exception as e:
            raise HTTPException(400, "invalid url") from e
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise HTTPException(400, "invalid url scheme")
        host = parsed.hostname or ""
        if not any(host == s or host.endswith("." + s) for s in _ALLOWED_IMG_HOST_SUFFIXES):
            raise HTTPException(400, f"host not allowed: {host}")

        _IMG_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha256(u.encode()).hexdigest()
        cache_path = _IMG_CACHE_DIR / f"{key}.bin"
        meta_path = _IMG_CACHE_DIR / f"{key}.ct"
        if cache_path.is_file() and meta_path.is_file():
            data = cache_path.read_bytes()
            ctype = meta_path.read_text(encoding="utf-8").strip() or "image/jpeg"
            return Response(
                content=data,
                media_type=ctype,
                headers={"Cache-Control": "public, max-age=604800"},
            )

        try:
            with httpx.Client(timeout=30.0, follow_redirects=True) as hx:
                r = hx.get(
                    u,
                    headers={
                        "user-agent": "Dart/3.4 (dart:io)",
                        "accept": "*/*",
                    },
                )
        except httpx.HTTPError as e:
            raise HTTPException(502, f"fetch failed: {e}") from e
        if r.status_code >= 400:
            raise HTTPException(502, f"upstream HTTP {r.status_code}")
        try:
            data = decode_image_payload(r.content)
        except Exception as e:
            # if already plain image, pass through
            if is_known_image(r.content):
                data = r.content
            else:
                raise HTTPException(502, f"decode failed: {e}") from e

        if data[:3] == b"\xff\xd8\xff":
            ctype = "image/jpeg"
        elif data[:8] == b"\x89PNG\r\n\x1a\n":
            ctype = "image/png"
        elif data[:6] in (b"GIF87a", b"GIF89a"):
            ctype = "image/gif"
        elif len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            ctype = "image/webp"
        else:
            ctype = "application/octet-stream"

        try:
            cache_path.write_bytes(data)
            meta_path.write_text(ctype, encoding="utf-8")
        except OSError:
            pass
        return Response(
            content=data,
            media_type=ctype,
            headers={"Cache-Control": "public, max-age=604800"},
        )

    def _home() -> Path:
        from moviedb.agent_files import ensure_factory

        h = Path(app.state.data_home)
        ensure_factory(h)
        return h

    def _spec_payload(spec: Any) -> dict[str, Any]:
        from moviedb.agent_files import spec_public

        return spec_public(spec)

    @app.get("/api/agent/list")
    def api_agent_list() -> Any:
        from moviedb.agent_files import list_agents

        agents = [
            {
                "id": a.id,
                "name": a.name,
                "model": a.model,
                "tools": a.tools,
            }
            for a in list_agents(_home())
        ]
        return {"agents": agents}

    @app.get("/api/agent/catalog")
    def api_agent_catalog() -> Any:
        from moviedb.agent_tools import catalog_schemas

        return {"tools": catalog_schemas()}

    @app.get("/api/agent/skills")
    def api_agent_skills() -> Any:
        from moviedb.agent_files import list_skills

        return {"skills": list_skills(_home())}

    @app.get("/api/agent/{agent_id}")
    def api_agent_get(agent_id: str) -> Any:
        from moviedb.agent_files import load_agent

        spec = load_agent(_home(), agent_id)
        if spec is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        return _spec_payload(spec)

    @app.put("/api/agent/{agent_id}")
    def api_agent_put(agent_id: str, body: dict[str, Any]) -> Any:
        from moviedb.agent_files import AgentSpec, save_agent

        try:
            spec = AgentSpec(
                id=agent_id,
                name=str(body.get("name") or agent_id),
                model=str(body.get("model") or "grok-4.6"),
                max_steps=int(body.get("max_steps") or 8),
                web_search=bool(body.get("web_search")),
                allow_write=bool(body.get("allow_write")),
                tools=list(body.get("tools") or []),
                skills=list(body.get("skills") or []),
                prompt=str(body.get("prompt") or ""),
            )
            save_agent(_home(), spec)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        loaded = spec
        return _spec_payload(loaded)

    @app.delete("/api/agent/{agent_id}")
    def api_agent_delete(agent_id: str) -> Any:
        from moviedb.agent_files import delete_agent

        ok = delete_agent(_home(), agent_id)
        if not ok:
            return JSONResponse({"error": "not found"}, status_code=404)
        return {"ok": True, "id": agent_id}

    @app.get("/api/agent/{agent_id}/memory")
    def api_agent_memory_get(agent_id: str) -> Any:
        from moviedb.agent_files import load_memory

        return {"id": agent_id, "text": load_memory(_home(), agent_id)}

    @app.put("/api/agent/{agent_id}/memory")
    def api_agent_memory_put(agent_id: str, body: dict[str, Any]) -> Any:
        from moviedb.agent_files import save_memory

        text = str(body.get("text") or "")
        save_memory(_home(), agent_id, text)
        return {"id": agent_id, "text": text}

    @app.post("/api/agent/chat")
    def api_agent_chat(body: dict[str, Any]) -> Any:
        import os

        from moviedb.agent_files import load_agent
        from moviedb.agent_runtime import events_to_sse, run_agent, run_agent_dsh, run_agent_openai

        agent_id = str(body.get("agent") or "finder")
        message = str(body.get("message") or "").strip()
        session = body.get("session") or None
        if not message:
            return JSONResponse({"error": "message required"}, status_code=400)
        spec = load_agent(_home(), agent_id)
        if spec is None:
            return JSONResponse({"error": "agent not found"}, status_code=404)
        if not chat_sem.acquire(blocking=False):
            return JSONResponse({"error": "too many agent chats"}, status_code=429)

        openai_base = os.environ.get("MOVIEDB_OPENAI_BASE_URL")
        openai_key = os.environ.get("MOVIEDB_OPENAI_API_KEY")
        backend = (os.environ.get("MOVIEDB_AGENT_BACKEND") or "").strip().lower()

        def gen() -> Any:
            from moviedb.agent_runtime import dsh_status

            try:
                with _client() as client:
                    if backend == "dsh" or (
                        not backend
                        and dsh_status()["ok"]
                        and not (openai_base and openai_key)
                    ):
                        run_evs = run_agent_dsh(
                            spec=spec,
                            message=message,
                            home=_home(),
                            client=client,
                            session=session,
                        )
                    elif backend == "openai" or (
                        openai_base and openai_key and backend != "grok"
                    ):
                        run_evs = run_agent_openai(
                            spec=spec,
                            message=message,
                            home=_home(),
                            client=client,
                            base_url=openai_base,
                            api_key=openai_key,
                            model=os.environ.get("MOVIEDB_OPENAI_MODEL") or spec.model,
                            session=session,
                        )
                    else:
                        run_evs = run_agent(
                            spec=spec,
                            message=message,
                            home=_home(),
                            grok_bin=getattr(app.state, "grok_bin", None),
                            session=session,
                            client=client,
                        )
                    for ev in run_evs:
                        yield events_to_sse([ev])
            finally:
                chat_sem.release()

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    if STATIC_DIR.is_dir():
        app.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")

    @app.get("/")
    def index() -> FileResponse:
        index_path = STATIC_DIR / "index.html"
        if not index_path.is_file():
            raise HTTPException(404, "UI not built")
        return FileResponse(index_path)

    return app


def run_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    *,
    ui_token: str | None = None,
    allow_open: bool = False,
) -> None:
    import uvicorn

    app = create_app(ui_token=ui_token, allow_open=allow_open)
    uvicorn.run(app, host=host, port=port, log_level="info")
