from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from getpass import getpass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import typer

from moviedb.client import JavdbClient
from moviedb.contract import ToolResult
from moviedb.errors import MoviedbError
from moviedb.output import (
    dump_json,
    emit_tool_result,
    ok,
    print_candidates,
    print_movies_table,
)
from moviedb.resolve import AmbiguousError, ResolveNotFound, Resolver
from moviedb.session import load_auth, login, save_auth
from moviedb.works import WorksQuery, filter_top_by_detail_tags, run_works

app = typer.Typer(add_completion=False, no_args_is_help=True)
movie_app = typer.Typer(add_completion=False, no_args_is_help=True)
actor_app = typer.Typer(add_completion=False, no_args_is_help=True)
favorites_app = typer.Typer(add_completion=False, no_args_is_help=True)
list_app = typer.Typer(add_completion=False, no_args_is_help=True)
rank_app = typer.Typer(add_completion=False, no_args_is_help=True)
queue_app = typer.Typer(add_completion=False, no_args_is_help=True)
magnet_app = typer.Typer(add_completion=False, no_args_is_help=True)
config_app = typer.Typer(add_completion=False, no_args_is_help=True)
db_app = typer.Typer(add_completion=False, no_args_is_help=True)
report_app = typer.Typer(add_completion=False, no_args_is_help=True)
download_app = typer.Typer(add_completion=False, no_args_is_help=True)
scrape_app = typer.Typer(add_completion=False, no_args_is_help=True)
auth_app = typer.Typer(add_completion=False, no_args_is_help=True)
tag_app = typer.Typer(add_completion=False, no_args_is_help=True)
top_app = typer.Typer(
    add_completion=False,
    invoke_without_command=True,
    no_args_is_help=False,
    help="TOP250 list / detail-tag filter.",
)
app.add_typer(movie_app, name="movie")
app.add_typer(actor_app, name="actor")
app.add_typer(favorites_app, name="favorites")
app.add_typer(list_app, name="list")
app.add_typer(rank_app, name="rank")
app.add_typer(queue_app, name="queue")
app.add_typer(magnet_app, name="magnet")
app.add_typer(config_app, name="config")
app.add_typer(db_app, name="db")
app.add_typer(report_app, name="report")
app.add_typer(download_app, name="download")
app.add_typer(scrape_app, name="scrape")
app.add_typer(auth_app, name="auth")
app.add_typer(top_app, name="top")
app.add_typer(tag_app, name="tag")


def _client_with_optional_auth() -> JavdbClient:
    client = JavdbClient()
    state = load_auth()
    if state:
        client.set_token(state.token)
        if state.device_uuid:
            client.config.device_uuid = state.device_uuid
    return client


def _require_auth(client: JavdbClient) -> None:
    if not client.token:
        typer.echo("login required: moviedb login", err=True)
        raise typer.Exit(2)


def _handle(e: Exception) -> None:
    if isinstance(e, AmbiguousError):
        print_candidates(e.candidates)
        raise typer.Exit(2) from e
    if isinstance(e, MoviedbError):
        typer.echo(str(e), err=True)
        raise typer.Exit(1) from e
    raise e


def _emit_or_handle(result: ToolResult, *, as_json: bool) -> ToolResult:
    """Emit JSON envelope when as_json; on failure always exit via contract codes."""
    if as_json:
        emit_tool_result(result, as_json=True)
        return result
    if not result.ok:
        emit_tool_result(result, as_json=False)
    return result


def _movies_list(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [m for m in data if isinstance(m, dict)]
    if not isinstance(data, dict):
        return []
    for key in ("movies", "data"):
        v = data.get(key)
        if isinstance(v, list):
            return [m for m in v if isinstance(m, dict)]
    return []


def _actors_list(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [a for a in data if isinstance(a, dict)]
    if not isinstance(data, dict):
        return []
    for key in ("actors", "data"):
        v = data.get(key)
        if isinstance(v, list):
            return [a for a in v if isinstance(a, dict)]
    return []


def _print_actors_table(actors: list[dict[str, Any]]) -> None:
    if not actors:
        typer.echo("(no actors)")
        return
    for i, a in enumerate(actors, 1):
        aid = str(a.get("id") or "")
        name = str(a.get("name") or a.get("name_zht") or "")
        extra = str(a.get("other_name") or a.get("videos_count") or "")
        typer.echo(f"{i:>3}  {aid}\t{name}\t{extra}")


def _extract_image_urls(movie: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    for key in (
        "cover_url",
        "image",
        "image_url",
        "big_cover_url",
        "thumb_url",
        "poster_url",
    ):
        v = movie.get(key)
        if isinstance(v, str) and v.startswith("http"):
            urls.append(v)
    for key in ("images", "preview_images", "samples", "sample_images", "screenshots"):
        v = movie.get(key)
        if isinstance(v, list):
            for item in v:
                if isinstance(item, str) and item.startswith("http"):
                    urls.append(item)
                elif isinstance(item, dict):
                    # prefer large_url (HD samples) over thumb_url
                    for k in (
                        "large_url",
                        "large",
                        "big",
                        "url",
                        "src",
                        "image",
                        "thumb_url",
                        "thumb",
                    ):
                        u = item.get(k)
                        if isinstance(u, str) and u.startswith("http"):
                            urls.append(u)
                            break
    # dedupe preserve order
    seen: set[str] = set()
    out: list[str] = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def _image_filename(url: str, index: int) -> str:
    path = urlparse(url).path
    base = Path(path).name or f"img_{index}"
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base)
    if not Path(base).suffix:
        base = f"{base}.jpg"
    return f"{index:02d}_{base}"


@app.command("recon-smoke")
def recon_smoke(
    q: str = typer.Option("SSIS-001", help="search query for smoke test"),
) -> None:
    """startup + search + first movie detail (no login)."""
    try:
        with JavdbClient() as client:
            startup = client.startup()
            search = client.search(q)
            movies = []
            if isinstance(search.data, dict):
                movies = search.data.get("movies") or []
            if not movies:
                typer.echo("search returned no movies", err=True)
                raise typer.Exit(2)
            mid = movies[0]["id"]
            detail = client.movie(mid)
            dump_json(
                {
                    "startup_ok": startup.ok,
                    "search_ok": search.ok,
                    "movie_id": mid,
                    "number": movies[0].get("number"),
                    "detail_ok": detail.ok,
                    "detail": detail.data,
                }
            )
    except MoviedbError as e:
        _handle(e)


@app.command("login")
def login_cmd(
    username: str | None = typer.Option(None, "--username", "-u", envvar="JAVDB_USER"),
    password: str | None = typer.Option(None, "--password", "-p", envvar="JAVDB_PASS"),
) -> None:
    """Interactive/env login; saves token to ~/.config/moviedb/auth.json."""
    user = username or typer.prompt("username/email")
    pw = password or getpass("password: ")
    try:
        with JavdbClient() as client:
            state = login(client, user, pw)
            path = save_auth(state)
            typer.echo(f"saved auth -> {path} (user={state.username})")
    except MoviedbError as e:
        _handle(e)


@app.command("search")
def search_cmd(
    q: str = typer.Argument(..., help="keyword / number / name"),
    type_: str | None = typer.Option(
        None, "--type", help="movie|actor|director|maker|series|code|list"
    ),
    zone: str | None = typer.Option(None, "--zone", help="censored|uncensored|western|fc2|all"),
    sort: str | None = typer.Option(None, "--sort", help="movie_sort_by"),
    page: int = typer.Option(1, "--page"),
    limit: int | None = typer.Option(None, "--limit"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    try:
        with _client_with_optional_auth() as client:
            env = client.search(
                q, page=page, type_=type_, zone=zone, sort=sort, limit=limit
            )
            data = env.data or {}
            if as_json:
                dump_json(data)
                return
            if not isinstance(data, dict):
                dump_json(data)
                return
            movies = data.get("movies")
            if isinstance(movies, list) and movies and (type_ in (None, "movie")):
                print_movies_table([m for m in movies if isinstance(m, dict)])
                return
            # generic entity lists
            for key in ("actors", "directors", "makers", "series", "codes", "lists"):
                items = data.get(key)
                if isinstance(items, list) and items:
                    for it in items:
                        if not isinstance(it, dict):
                            continue
                        typer.echo(
                            f"{it.get('id', '')}\t{it.get('name') or it.get('name_zht') or ''}"
                        )
                    return
            dump_json(data)
    except Exception as e:
        _handle(e)


@app.command("works")
def works_cmd(
    actor: list[str] | None = typer.Option(None, "--actor", "-a"),
    tag: list[str] | None = typer.Option(None, "--tag", "-t"),
    single: bool = typer.Option(False, "--single", "-s", help="main flag s 单体"),
    playable: bool = typer.Option(False, "-p", help="main p 可播"),
    magnet: bool = typer.Option(False, "-m", help="main m 磁链"),
    subtitle: bool = typer.Option(False, "-c", help="main c 字幕"),
    zone: str = typer.Option("censored", "--zone"),
    year: str = typer.Option("", "--year"),
    month: str = typer.Option("", "--month"),
    list_id: str | None = typer.Option(None, "--list"),
    director: str | None = typer.Option(None, "--director", "-d"),
    maker: str | None = typer.Option(None, "--maker"),
    code: str | None = typer.Option(None, "--code"),
    series: str | None = typer.Option(None, "--series"),
    sort: str = typer.Option("release", "--sort"),
    order: str = typer.Option("desc", "--order"),
    page: int = typer.Option(1, "--page"),
    limit: int = typer.Option(20, "--limit"),
    all_pages: bool = typer.Option(False, "--all", help="paginate up to max-pages"),
    max_pages: int = typer.Option(50, "--max-pages"),
    co_star: bool = typer.Option(False, "--co-star", help="intersect ≥2 actors"),
    since: str = typer.Option("", "--since", help="YYYY-MM-DD release lower bound"),
    exclude_actor: list[str] | None = typer.Option(None, "--exclude-actor"),
    exclude_tag: list[str] | None = typer.Option(None, "--exclude-tag"),
    solo_strict: bool = typer.Option(False, "--solo-strict"),
    top: str | None = typer.Option(None, "--top", help="intersect movies/top year|all"),
    random_n: int | None = typer.Option(None, "--random", help="random sample N"),
    owned: bool = typer.Option(False, "--owned", help="L1 only owned"),
    missing: bool = typer.Option(False, "--missing", help="L1 not owned"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Composite filmography / tag browse via /movies/tags."""
    main: list[str] = []
    if playable:
        main.append("p")
    if magnet:
        main.append("m")
    if subtitle:
        main.append("c")
    if single:
        main.append("s")
    owned_mode = "owned" if owned else ("missing" if missing else None)
    try:
        from moviedb.config_store import load_config
        from moviedb.services import works_list

        cfg = load_config()
        ex_actors = list(exclude_actor or []) + list(cfg.get("exclude_actors") or [])
        ex_tags = list(exclude_tag or []) + list(cfg.get("exclude_tags") or [])
        owned_numbers = None
        if owned_mode:
            from moviedb.db import connect, owned_numbers as _owned

            owned_numbers = _owned(connect())
        q = WorksQuery(
            actors=list(actor or []),
            tags=list(tag or []),
            main=main,
            zone=zone,
            year=year,
            month=month,
            list_id=list_id,
            director=director,
            maker=maker,
            code=code,
            series=series,
            sort=sort,
            order=order,
            page=page,
            limit=limit,
            single=single,
            all_pages=all_pages,
            max_pages=max_pages,
            co_star=co_star,
            since=since,
            exclude_actors=ex_actors,
            exclude_tags=ex_tags,
            solo_strict=solo_strict,
            top_year=top,
            random_n=random_n,
            owned_mode=owned_mode,
            owned_numbers=owned_numbers,
        )
        filter_echo = {
            "actors": q.actors,
            "tags": q.tags,
            "main": q.main,
            "zone": q.zone,
            "year": q.year or None,
            "month": q.month or None,
            "sort": q.sort,
            "order": q.order,
            "co_star": q.co_star,
            "top": q.top_year,
            "owned_mode": q.owned_mode,
        }
        with _client_with_optional_auth() as client:
            result = works_list(client, q, filter_echo=filter_echo)
            if as_json:
                _emit_or_handle(result, as_json=True)
                return
            _emit_or_handle(result, as_json=False)
            movies = (result.data or {}).get("movies") or []
            meta = result.meta or {}
            if top is not None and not movies and result.data:
                typer.echo(
                    f"(no movies; pool_before_top="
                    f"{(result.data or {}).get('pool_before_top')} "
                    f"top_count={(result.data or {}).get('top_count')})",
                    err=True,
                )
            print_movies_table(movies)
    except Exception as e:
        _handle(e)


@movie_app.command("get")
def movie_get(
    ref: str = typer.Argument(..., help="id or number"),
    as_json: bool = typer.Option(True, "--json/--table", help="default json"),
    cache: bool = typer.Option(False, "--cache", help="also upsert into local tag index"),
    magnets: bool = typer.Option(
        False, "--magnets", help="include magnets list in envelope data.movie"
    ),
) -> None:
    from moviedb.services import movie_get as svc_movie_get

    try:
        with _client_with_optional_auth() as client:
            result = svc_movie_get(
                client, ref, cache=cache, include_magnets=magnets
            )
            if as_json:
                _emit_or_handle(result, as_json=True)
                return
            _emit_or_handle(result, as_json=False)
            movie = (result.data or {}).get("movie")
            if isinstance(movie, dict):
                print_movies_table([movie])
            else:
                dump_json(result.to_dict())
    except Exception as e:
        _handle(e)


@movie_app.command("cache")
def movie_cache_cmd(
    refs: list[str] = typer.Argument(..., help="id or number (one or more)"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Fetch detail(s) and upsert into local movies/movie_tags index."""
    from moviedb.db import cache_movie_detail, connect
    from moviedb.tag_canon import canonize_movie_tags

    results: list[dict[str, Any]] = []
    try:
        with _client_with_optional_auth() as client:
            resolver = Resolver(client)
            conn = connect()
            for ref in refs:
                mid = resolver.movie(ref)
                env = client.movie(mid)
                movie = (env.data or {}).get("movie") if isinstance(env.data, dict) else None
                if not isinstance(movie, dict):
                    results.append({"ref": ref, "ok": False, "error": "no movie"})
                    continue
                cache_movie_detail(conn, movie)
                canons = sorted(canonize_movie_tags(movie.get("tags")))
                results.append(
                    {
                        "ref": ref,
                        "ok": True,
                        "id": movie.get("id"),
                        "number": movie.get("number"),
                        "tags_canon": canons,
                        "tag_count": len(canons),
                    }
                )
        if as_json:
            dump_json({"cached": results, "count": sum(1 for r in results if r.get("ok"))})
        else:
            for r in results:
                if r.get("ok"):
                    typer.echo(
                        f"ok {r.get('number') or r.get('id')} tags={','.join(r.get('tags_canon') or [])}"
                    )
                else:
                    typer.echo(f"ERR {r.get('ref')} {r.get('error')}", err=True)
    except Exception as e:
        _handle(e)


@movie_app.command("enrich")
def movie_enrich_cmd(
    refs: list[str] | None = typer.Argument(
        None, help="id or number (one or more); optional with --from"
    ),
    provider: str = typer.Option(
        "javdatabase", "--provider", help="javdatabase (default)"
    ),
    from_src: str | None = typer.Option(
        None,
        "--from",
        help="batch source: top | owned (uses --year / L1 library)",
    ),
    year: str | None = typer.Option(
        None, "--year", help="TOP year for --from top (omit = all-time list)"
    ),
    limit: int = typer.Option(50, "--limit", help="batch max items"),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="list numbers only; no external fetch"
    ),
    cache: bool = typer.Option(True, "--cache/--no-cache", help="write local tag index"),
    refresh: bool = typer.Option(False, "--refresh", help="bypass HTML disk cache"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Merge JavDB detail with external high-quality fields (filtered genres/plot)."""
    from moviedb.db import cache_movie_detail, connect, owned_numbers
    from moviedb.enrich import merge_enrich_into_movie
    from moviedb.enrich_javdatabase import JavdatabaseProvider
    from moviedb.tag_canon import canonize_movie_tags
    from moviedb.works import fetch_top_movies

    if provider not in ("javdatabase", "jdb", "jd"):
        typer.echo(f"unknown provider {provider!r}; use javdatabase", err=True)
        raise typer.Exit(2)

    ref_list = list(refs or [])
    from_key = (from_src or "").strip().lower() or None
    if from_key and from_key not in ("top", "owned"):
        typer.echo(f"unknown --from {from_src!r}; use top|owned", err=True)
        raise typer.Exit(2)
    if not ref_list and not from_key:
        typer.echo("need refs and/or --from top|owned", err=True)
        raise typer.Exit(2)

    results: list[dict[str, Any]] = []
    try:
        with _client_with_optional_auth() as client:
            resolver = Resolver(client)
            conn = connect() if (cache or from_key == "owned" or dry_run) else None

            # resolve batch refs
            work_refs: list[str] = list(ref_list)
            if from_key == "top":
                tops = fetch_top_movies(client, year=year)
                for m in tops:
                    if not isinstance(m, dict):
                        continue
                    n = m.get("number") or m.get("id")
                    if n:
                        work_refs.append(str(n))
            elif from_key == "owned":
                if conn is None:
                    conn = connect()
                for n in sorted(owned_numbers(conn)):
                    work_refs.append(n)

            # de-dupe preserving order
            seen_refs: set[str] = set()
            deduped: list[str] = []
            for r in work_refs:
                key = r.strip()
                if not key or key in seen_refs:
                    continue
                seen_refs.add(key)
                deduped.append(key)
            work_refs = deduped[: max(1, int(limit))] if deduped else []

            if dry_run:
                payload = {
                    "dry_run": True,
                    "from": from_key,
                    "year": year,
                    "limit": limit,
                    "count": len(work_refs),
                    "refs": work_refs,
                }
                if as_json:
                    dump_json(payload)
                else:
                    for r in work_refs:
                        typer.echo(r)
                    typer.echo(f"# count={len(work_refs)} limit={limit}", err=True)
                return

            if cache and conn is None:
                conn = connect()

            with JavdatabaseProvider() as prov:
                for ref in work_refs:
                    try:
                        mid = resolver.movie(ref)
                        env = client.movie(mid)
                        movie = (
                            (env.data or {}).get("movie")
                            if isinstance(env.data, dict)
                            else None
                        )
                        if not isinstance(movie, dict):
                            results.append(
                                {"ref": ref, "ok": False, "error": "no javdb movie"}
                            )
                            continue
                        number = str(movie.get("number") or ref)
                        er = prov.fetch(number, use_cache=not refresh)
                        before = sorted(canonize_movie_tags(movie.get("tags")))
                        merged = merge_enrich_into_movie(movie, er)
                        after = list(merged.get("tags_canon") or [])
                        added = sorted(set(after) - set(before))
                        unmapped = list(merged.get("unmapped_genres") or [])
                        if er and getattr(er, "unmapped_genres", None):
                            # prefer merge union; already set
                            pass
                        if cache and conn is not None:
                            cache_movie_detail(conn, merged)
                        plot_full = merged.get("plot") or (
                            er.plot if er and er.plot else None
                        )
                        results.append(
                            {
                                "ref": ref,
                                "ok": True,
                                "id": movie.get("id"),
                                "number": number,
                                "provider": provider,
                                "provider_ok": bool(er and er.ok),
                                "provider_error": (
                                    None
                                    if (er and er.ok)
                                    else (er.error if er else "no result")
                                ),
                                "genres_clean": list(er.genres_clean) if er else [],
                                "genres_dropped_noise": sorted(
                                    set(er.genres) - set(er.genres_clean)
                                )
                                if er
                                else [],
                                "unmapped_genres": unmapped,
                                "title_en": merged.get("title_en"),
                                "maker": merged.get("maker"),
                                "series": merged.get("series"),
                                "plot_len": len(plot_full or ""),
                                "tags_canon_before": before,
                                "tags_canon": after,
                                "canons_added": added,
                                "plot": (plot_full or "")[:240] or None,
                                "plot_full": plot_full,
                                "cached": cache,
                            }
                        )
                    except Exception as e:  # noqa: BLE001
                        results.append(
                            {"ref": ref, "ok": False, "error": f"{type(e).__name__}: {e}"}
                        )
        if as_json:
            dump_json(
                {
                    "enriched": results,
                    "count": sum(1 for r in results if r.get("ok")),
                    "from": from_key,
                    "year": year,
                    "limit": limit,
                }
            )
        else:
            for r in results:
                if not r.get("ok"):
                    typer.echo(f"ERR {r.get('ref')} {r.get('error')}", err=True)
                    continue
                um = ",".join(r.get("unmapped_genres") or []) or "∅"
                typer.echo(
                    f"ok {r.get('number')} +{','.join(r.get('canons_added') or []) or '∅'} "
                    f"plot={r.get('plot_len')} unmapped={um} "
                    f"provider_ok={r.get('provider_ok')}"
                )
    except Exception as e:
        _handle(e)


@movie_app.command("magnets")
def movie_magnets(
    ref: str,
    best: bool = typer.Option(False, "--best", help="pick best magnet only"),
    cnsub: bool = typer.Option(False, "--cnsub"),
    hd: bool = typer.Option(False, "--hd"),
    min_size: int = typer.Option(0, "--min-size", help="min size (API unit)"),
    uri: bool = typer.Option(False, "--uri", help="print magnet URI lines"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    from moviedb.magnets import magnet_uri
    from moviedb.services import movie_magnets as svc_magnets

    try:
        with _client_with_optional_auth() as client:
            result = svc_magnets(
                client, ref, best=best, cnsub=cnsub, hd=hd, min_size=min_size
            )
            if as_json:
                _emit_or_handle(result, as_json=True)
                return
            _emit_or_handle(result, as_json=False)
            data = result.data or {}
            if best:
                mags = [data["magnet"]] if data.get("magnet") else []
            else:
                mags = list(data.get("magnets") or [])
            if uri or best:
                for m in mags:
                    if not isinstance(m, dict):
                        continue
                    u = magnet_uri(m)
                    if u:
                        typer.echo(u)
                    else:
                        typer.echo(str(m.get("hash") or ""))
                return
            dump_json({"magnets": mags, "count": len(mags)})
    except Exception as e:
        _handle(e)


@movie_app.command("open")
def movie_open(ref: str) -> None:
    """Print web mirror URL for movie."""
    try:
        from moviedb.config_store import load_config

        cfg = load_config()
        base = str(cfg.get("web_base") or "https://javdb.com").rstrip("/")
        with _client_with_optional_auth() as client:
            mid = Resolver(client).movie(ref)
            typer.echo(f"{base}/v/{mid}")
    except Exception as e:
        _handle(e)


@movie_app.command("missav")
def movie_missav(
    ref: str,
    resolve: bool = typer.Option(True, "--resolve/--no-resolve"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Print MissAV external play URL candidates for a movie number."""
    try:
        from moviedb.missav import missav_candidates, resolve_missav_url

        with _client_with_optional_auth() as client:
            mid = Resolver(client).movie(ref)
            env = client.movie(mid)
            movie = (env.data or {}).get("movie") if isinstance(env.data, dict) else {}
            number = str((movie or {}).get("number") or ref)
        hit = resolve_missav_url(number) if resolve else {
            "ok": False,
            "url": (missav_candidates(number) or [""])[0],
            "candidates": missav_candidates(number),
            "number": number,
        }
        hit["movie_id"] = mid
        hit["number"] = number
        if as_json:
            dump_json(hit)
        else:
            typer.echo(hit.get("url") or "")
            if not hit.get("ok"):
                typer.echo("(unverified)", err=True)
    except Exception as e:
        _handle(e)


@movie_app.command("similar")
def movie_similar(ref: str, as_json: bool = typer.Option(False, "--json")) -> None:
    """Best-effort similar movies from detail payload fields."""
    try:
        with _client_with_optional_auth() as client:
            mid = Resolver(client).movie(ref)
            env = client.movie(mid)
            data = env.data or {}
            movie = data.get("movie") if isinstance(data, dict) else None
            if not isinstance(movie, dict):
                movie = data if isinstance(data, dict) else {}
            sim = (
                movie.get("may_also_like")
                or movie.get("similar_movies")
                or movie.get("related_movies")
                or (data.get("may_also_like") if isinstance(data, dict) else None)
                or []
            )
            if as_json:
                dump_json(sim)
            elif isinstance(sim, list):
                print_movies_table([m for m in sim if isinstance(m, dict)])
            else:
                dump_json(sim)
    except Exception as e:
        _handle(e)


@movie_app.command("reviews")
def movie_reviews(
    ref: str,
    page: int = 1,
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    try:
        with _client_with_optional_auth() as client:
            mid = Resolver(client).movie(ref)
            env = client.reviews(mid, page=page)
            # always machine-readable; --json kept for CLI consistency
            dump_json(env.data)
            _ = as_json
    except Exception as e:
        _handle(e)


@movie_app.command("preview")
def movie_preview(
    ref: str,
    output: str = typer.Option(..., "--output", "-o", help="output .ts path"),
    max_segments: int | None = typer.Option(
        None, "--max-segments", help="limit segments (debug)"
    ),
) -> None:
    """Download free preview HLS (AES-128) to a local .ts file. No VIP needed."""
    try:
        with _client_with_optional_auth() as client:
            mid = Resolver(client).movie(ref)
            n = client.download_preview(mid, output, max_segments=max_segments)
            typer.echo(f"wrote {n} bytes -> {output}")
    except Exception as e:
        _handle(e)


@movie_app.command("images")
def movie_images(
    ref: str,
    output: Path = typer.Option(..., "--output", "-o", help="output directory"),
    workers: int = typer.Option(8, "--workers", help="parallel downloads"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Download cover/sample images (CDN XOR decode)."""
    try:
        with _client_with_optional_auth() as client:
            mid = Resolver(client).movie(ref)
            env = client.movie(mid)
            data = env.data or {}
            movie = data.get("movie") if isinstance(data, dict) else None
            if not isinstance(movie, dict):
                movie = data if isinstance(data, dict) else {}
            urls = _extract_image_urls(movie)
            if not urls:
                typer.echo("no image urls in movie detail", err=True)
                raise typer.Exit(2)
            output.mkdir(parents=True, exist_ok=True)
            jobs = [(u, output / _image_filename(u, i)) for i, u in enumerate(urls, 1)]

            def fetch(u: str) -> bytes:
                import httpx

                try:
                    r = client._client.get(
                        u,
                        headers={
                            "user-agent": client.config.user_agent,
                            "accept-language": client.config.accept_language,
                        },
                    )
                except httpx.HTTPError as e:
                    from moviedb.errors import TransportError

                    raise TransportError(str(e)) from e
                if r.status_code >= 400:
                    from moviedb.errors import TransportError

                    raise TransportError(f"HTTP {r.status_code}")
                return r.content

            from moviedb.media import download_image

            results: list[dict[str, Any]] = []

            def one(url: str, dest: Path) -> dict[str, Any]:
                try:
                    n = download_image(url, dest, fetch)
                    return {"url": url, "path": str(dest), "bytes": n, "ok": True}
                except Exception as e:  # noqa: BLE001
                    return {"url": url, "path": str(dest), "error": str(e), "ok": False}

            with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                futs = [pool.submit(one, u, d) for u, d in jobs]
                for f in as_completed(futs):
                    results.append(f.result())
            results.sort(key=lambda r: r.get("path") or "")
            if as_json:
                dump_json(results)
            else:
                for r in results:
                    if r.get("ok"):
                        typer.echo(f"{r['bytes']}\t{r['path']}")
                    else:
                        typer.echo(f"ERR\t{r['path']}\t{r.get('error')}", err=True)
    except Exception as e:
        _handle(e)


@movie_app.command("related")
def movie_related(ref: str, as_json: bool = typer.Option(True, "--json/--table")) -> None:
    try:
        with _client_with_optional_auth() as client:
            mid = Resolver(client).movie(ref)
            env = client.lists_related(mid)
            dump_json(env.data)
    except Exception as e:
        _handle(e)


@movie_app.command("want")
def movie_want(ref: str) -> None:
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            mid = Resolver(client).movie(ref)
            client.post_review(mid, "want_watch")
            ok(f"want {mid}")
    except Exception as e:
        _handle(e)


@movie_app.command("watched")
def movie_watched(
    ref: str,
    score: int | None = typer.Option(None, "--score"),
    content: str | None = typer.Option(None, "--content"),
) -> None:
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            mid = Resolver(client).movie(ref)
            client.post_review(mid, "watched", score=score, content=content)
            ok(f"watched {mid}")
    except Exception as e:
        _handle(e)


@movie_app.command("unmark")
def movie_unmark(
    ref: str,
    review_id: str = typer.Option(..., "--review-id", help="review id to delete"),
) -> None:
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            mid = Resolver(client).movie(ref)
            client.delete_review(mid, review_id)
            ok(f"unmark {mid} review={review_id}")
    except Exception as e:
        _handle(e)


@actor_app.command("get")
def actor_get_cmd(
    ref: str,
    zone: str = typer.Option("censored", "--zone"),
    enrich: bool = typer.Option(True, "--enrich/--no-enrich"),
) -> None:
    try:
        with _client_with_optional_auth() as client:
            aid = Resolver(client).entity("actor", ref, zone=zone)
            env = client.actor(aid)
            data = env.data or {}
            actor = data.get("actor") if isinstance(data, dict) else None
            if not isinstance(actor, dict):
                actor = data if isinstance(data, dict) else {}
            out: dict = {"actor": actor, "raw": data, "gfriends": None}
            if enrich and isinstance(actor, dict):
                names = [
                    str(actor.get("name") or ""),
                    str(actor.get("name_zht") or ""),
                    str(actor.get("name_en") or ""),
                ]
                other = str(actor.get("other_name") or "")
                if other:
                    names.extend(
                        p.strip()
                        for p in other.replace("，", ",").split(",")
                        if p.strip()
                    )
                try:
                    from moviedb.gfriends import GfriendsResolver

                    out["gfriends"] = GfriendsResolver().resolve(
                        [n for n in names if n]
                    )
                except Exception as e:  # noqa: BLE001
                    out["gfriends"] = {"error": str(e)}
            dump_json(out)
    except Exception as e:
        _handle(e)


@actor_app.command("works")
def actor_works_cmd(
    ref: str,
    tag: list[str] | None = typer.Option(None, "--tag", "-t"),
    single: bool = typer.Option(False, "--single", "-s"),
    zone: str = typer.Option("censored", "--zone"),
    sort: str = typer.Option("release", "--sort"),
    order: str = typer.Option("desc", "--order"),
    page: int = typer.Option(1, "--page"),
    limit: int = typer.Option(20, "--limit"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    works_cmd(
        actor=[ref],
        tag=tag,
        single=single,
        playable=False,
        magnet=False,
        subtitle=False,
        zone=zone,
        year="",
        month="",
        list_id=None,
        director=None,
        maker=None,
        code=None,
        series=None,
        sort=sort,
        order=order,
        page=page,
        limit=limit,
        all_pages=False,
        max_pages=50,
        co_star=False,
        since="",
        exclude_actor=None,
        exclude_tag=None,
        solo_strict=False,
        top=None,
        random_n=None,
        owned=False,
        missing=False,
        as_json=as_json,
    )


@actor_app.command("collect")
def actor_collect_cmd(ref: str) -> None:
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            aid = Resolver(client).entity("actor", ref)
            client.actor_collect_action(aid, "collect")
            ok(f"collect {aid}")
    except Exception as e:
        _handle(e)


@actor_app.command("uncollect")
def actor_uncollect_cmd(ref: str) -> None:
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            aid = Resolver(client).entity("actor", ref)
            client.actor_collect_action(aid, "uncollect")
            ok(f"uncollect {aid}")
    except Exception as e:
        _handle(e)


# backward-compatible flat command
@app.command("collected-actors")
def collected_actors(
    page: int = 1,
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            env = client.collected_actors(page=page)
            dump_json(env.data)
            _ = as_json
    except Exception as e:
        _handle(e)


@favorites_app.command("list")
def favorites_list(page: int = 1, as_json: bool = typer.Option(False, "--json")) -> None:
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            env = client.collected_actors(page=page)
            data = env.data or {}
            if as_json:
                dump_json(data)
                return
            actors = []
            if isinstance(data, dict):
                actors = data.get("actors") or data.get("collected_actors") or []
            if not actors and isinstance(data, list):
                actors = data
            for a in actors:
                if isinstance(a, dict):
                    typer.echo(f"{a.get('id', '')}\t{a.get('name') or ''}")
                else:
                    typer.echo(str(a))
    except Exception as e:
        _handle(e)


@favorites_app.command("add")
def favorites_add(ref: str) -> None:
    actor_collect_cmd(ref)


@favorites_app.command("remove")
def favorites_remove(ref: str) -> None:
    actor_uncollect_cmd(ref)


@favorites_app.command("works")
def favorites_works(
    per_actor: int = typer.Option(5, "--per-actor"),
    zone: str = typer.Option("censored", "--zone"),
    sort: str = typer.Option("release", "--sort"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Latest N works per collected actor, merged by release date."""
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            env = client.collected_actors(page=1)
            data = env.data or {}
            actors = []
            if isinstance(data, dict):
                actors = data.get("actors") or data.get("collected_actors") or []
            resolver = Resolver(client)
            merged: list[dict[str, Any]] = []
            seen: set[str] = set()
            for a in actors:
                if not isinstance(a, dict):
                    continue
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
                        limit=per_actor,
                        page=1,
                    ),
                )
                for m in batch:
                    mid = str(m.get("id") or "")
                    if mid and mid in seen:
                        continue
                    if mid:
                        seen.add(mid)
                    m = dict(m)
                    m["_actor_id"] = aid
                    m["_actor_name"] = a.get("name")
                    merged.append(m)
            merged.sort(
                key=lambda m: str(m.get("release_date") or m.get("date") or ""),
                reverse=True,
            )
            if as_json:
                dump_json({"movies": merged, "count": len(merged)})
            else:
                print_movies_table(merged)
    except Exception as e:
        _handle(e)


@list_app.command("mine")
def list_mine(
    page: int = 1,
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            env = client.lists_simple(page=page)
            data = env.data
            if as_json:
                dump_json(data)
                return
            lists = []
            if isinstance(data, dict):
                lists = data.get("lists") or data.get("data") or []
            if isinstance(data, list):
                lists = data
            for li in lists:
                if isinstance(li, dict):
                    typer.echo(f"{li.get('id', '')}\t{li.get('name') or ''}")
    except Exception as e:
        _handle(e)


@list_app.command("create")
def list_create(name: str = typer.Option(..., "--name")) -> None:
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            env = client.create_list(name)
            lid = ""
            if isinstance(env.data, dict):
                lst = env.data.get("list") or env.data
                if isinstance(lst, dict):
                    lid = str(lst.get("id") or "")
            ok(f"list {lid or name}")
            if env.data and not lid:
                dump_json(env.data)
    except Exception as e:
        _handle(e)


@list_app.command("add")
def list_add(list_ref: str, movie_ref: str) -> None:
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            r = Resolver(client)
            mid = r.movie(movie_ref)
            client.list_movie_action(list_ref, mid, "add")
            ok(f"list-add {list_ref} {mid}")
    except Exception as e:
        _handle(e)


@list_app.command("remove")
def list_remove(list_ref: str, movie_ref: str) -> None:
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            r = Resolver(client)
            mid = r.movie(movie_ref)
            client.list_movie_action(list_ref, mid, "remove")
            ok(f"list-remove {list_ref} {mid}")
    except Exception as e:
        _handle(e)


@list_app.command("works")
def list_works(
    list_ref: str,
    tag: list[str] | None = typer.Option(None, "--tag", "-t"),
    actor: list[str] | None = typer.Option(None, "--actor", "-a"),
    single: bool = typer.Option(False, "--single", "-s"),
    zone: str = typer.Option("censored", "--zone"),
    sort: str = typer.Option("release", "--sort"),
    order: str = typer.Option("desc", "--order"),
    page: int = typer.Option(1, "--page"),
    limit: int = typer.Option(20, "--limit"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    # list is primary entity; extra actor ignored at mask level for P0
    works_cmd(
        actor=actor,
        tag=tag,
        single=single,
        playable=False,
        magnet=False,
        subtitle=False,
        zone=zone,
        year="",
        month="",
        list_id=list_ref,
        director=None,
        maker=None,
        code=None,
        series=None,
        sort=sort,
        order=order,
        page=page,
        limit=limit,
        all_pages=False,
        max_pages=50,
        co_star=False,
        since="",
        exclude_actor=None,
        exclude_tag=None,
        solo_strict=False,
        top=None,
        random_n=None,
        owned=False,
        missing=False,
        as_json=as_json,
    )


@top_app.callback(invoke_without_command=True)
def top_cmd(
    ctx: typer.Context,
    year: str | None = typer.Option(None, "--year", help="YYYY or omit"),
    page: int = typer.Option(1, "--page"),
    as_json: bool = typer.Option(False, "--json"),
    all_pages: bool = typer.Option(
        False, "--all", help="paginate full TOP (ignore --page)"
    ),
) -> None:
    """GET /movies/top (default). Subcommand: filter."""
    if ctx.invoked_subcommand is not None:
        return
    from moviedb.services import top_list

    try:
        with _client_with_optional_auth() as client:
            result = top_list(
                client,
                year=year,
                page=None if all_pages else page,
                all_pages=all_pages,
                require_auth=True,
            )
            if as_json:
                _emit_or_handle(result, as_json=True)
                return
            _emit_or_handle(result, as_json=False)
            print_movies_table((result.data or {}).get("movies") or [])
    except Exception as e:
        _handle(e)


@top_app.command("filter")
def top_filter_cmd(
    tag: list[str] | None = typer.Option(
        None, "--tag", "-t", help="detail tag name (repeatable)"
    ),
    year: str | None = typer.Option(None, "--year", help="YYYY or omit (=all-time top)"),
    match: str = typer.Option("all", "--match", help="all|any"),
    approx: bool = typer.Option(
        True, "--approx/--exact", help="canon synonyms (default on)"
    ),
    workers: int = typer.Option(8, "--workers", help="parallel detail fetches"),
    cache: bool = typer.Option(False, "--cache", help="upsert each detail into local index"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Scan TOP detail tags (not /movies/tags mask). Use for rare kinks on the chart."""
    tags = list(tag or [])
    if not tags:
        typer.echo("need at least one --tag", err=True)
        raise typer.Exit(2)
    if match not in ("all", "any"):
        typer.echo("--match must be all|any", err=True)
        raise typer.Exit(2)
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            hits = filter_top_by_detail_tags(
                client,
                tags,
                year=year,
                match=match,
                approx=approx,
                workers=workers,
            )
            if cache and hits:
                from moviedb.db import cache_movie_detail, connect

                conn = connect()
                for h in hits:
                    # re-fetch minimal: store from hit payload
                    cache_movie_detail(
                        conn,
                        {
                            "id": h.get("id"),
                            "number": h.get("number"),
                            "title": h.get("title"),
                            "release_date": h.get("release_date"),
                            "score": h.get("score"),
                            "has_cnsub": h.get("has_cnsub"),
                            "magnets_count": h.get("magnets_count"),
                            "tags": h.get("tags") or [],
                        },
                        ranking=h.get("ranking"),
                    )
            if as_json:
                dump_json(
                    {
                        "movies": hits,
                        "count": len(hits),
                        "tags": tags,
                        "match": match,
                        "approx": approx,
                        "cached": cache,
                    }
                )
            else:
                if not hits:
                    typer.echo(
                        f"(no movies in top matching tags={tags} match={match} approx={approx})"
                    )
                else:
                    print_movies_table(hits)
    except Exception as e:
        _handle(e)


@top_app.command("index")
def top_index_cmd(
    year: str | None = typer.Option(None, "--year"),
    workers: int = typer.Option(8, "--workers"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Fetch full TOP list details into local movies/movie_tags cache."""
    from moviedb.db import cache_movie_detail, connect, count_cached_movies
    from moviedb.works import fetch_top_movies

    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            tops = fetch_top_movies(client, year=year, workers=workers)
            conn = connect()
            ok_n = 0
            err_n = 0

            def fetch_one(
                item: dict[str, Any],
            ) -> tuple[dict[str, Any], dict[str, Any]] | None:
                mid = str(item.get("id") or "")
                if not mid:
                    return None
                try:
                    env = client.movie(mid)
                    movie = (
                        (env.data or {}).get("movie")
                        if isinstance(env.data, dict)
                        else None
                    )
                    if not isinstance(movie, dict):
                        return None
                    return item, movie
                except Exception:
                    return None

            # Parallel HTTP; SQLite writes stay on this thread.
            with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                futs = [pool.submit(fetch_one, m) for m in tops]
                for f in as_completed(futs):
                    pair = f.result()
                    if not pair:
                        err_n += 1
                        continue
                    item, movie = pair
                    try:
                        cache_movie_detail(conn, movie, ranking=item.get("ranking"))
                        ok_n += 1
                    except Exception:
                        err_n += 1
            payload = {
                "top": len(tops),
                "cached_ok": ok_n,
                "cached_err": err_n,
                "movies_cached_total": count_cached_movies(conn),
            }
            if as_json:
                dump_json(payload)
            else:
                ok(
                    f"top_index top={payload['top']} ok={ok_n} err={err_n} "
                    f"db_movies={payload['movies_cached_total']}"
                )
    except Exception as e:
        _handle(e)


@tag_app.command("search")
def tag_search_cmd(
    tag: list[str] | None = typer.Option(None, "--tag", "-t", help="canon/raw tag"),
    match: str = typer.Option("all", "--match", help="all|any"),
    limit: int = typer.Option(50, "--limit"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Search local movie tag index (run movie cache / top index first)."""
    from moviedb.db import connect
    from moviedb.services import tag_search

    tags = list(tag or [])
    conn = connect()
    result = tag_search(conn, tags, mode=match, limit=limit)
    if as_json:
        _emit_or_handle(result, as_json=True)
        return
    _emit_or_handle(result, as_json=False)
    data = result.data or {}
    hits = data.get("movies") or []
    if not hits:
        indexed = data.get("indexed") or 0
        canons = data.get("canons") or []
        if indexed == 0:
            typer.echo("(index empty; try: moviedb top index)")
        else:
            typer.echo(f"(no hits; indexed={indexed} canons={canons})")
    print_movies_table(hits)


@rank_app.command("movies")
def rank_movies(
    type_: str = typer.Option(
        "censored",
        "--type",
        help="censored|uncensored|western|fc2 (or 0-3; API needs digit)",
    ),
    period: str = typer.Option(
        "daily", "--period", help="daily|weekly|monthly (day|week|month ok)"
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """GET /api/v1/rankings."""
    from moviedb.filters import parse_zone

    period_n = {"day": "daily", "week": "weekly", "month": "monthly"}.get(
        period, period
    )
    try:
        # API only honors zone digit 0-3; bare names fall back to censored.
        type_api = str(parse_zone(type_))
    except ValueError:
        typer.echo(
            f"unknown --type {type_!r}; use censored|uncensored|western|fc2|0-3",
            err=True,
        )
        raise typer.Exit(2) from None
    try:
        with _client_with_optional_auth() as client:
            env = client.rankings(type_=type_api, period=period_n)
            data = env.data or {}
            if as_json:
                dump_json(data)
            else:
                print_movies_table(_movies_list(data))
    except Exception as e:
        _handle(e)


@rank_app.command("actors")
def rank_actors(
    period: str = typer.Option(
        "daily", "--period", help="daily|weekly|monthly"
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """GET /api/v1/rankings/actors."""
    try:
        with _client_with_optional_auth() as client:
            env = client.ranking_actors(period)
            data = env.data or {}
            if as_json:
                dump_json(data)
            else:
                _print_actors_table(_actors_list(data))
    except Exception as e:
        _handle(e)


@rank_app.command("playback")
def rank_playback(
    period: str = typer.Option("daily", "--period"),
    filter_by: str = typer.Option("all", "--filter", help="playback filter_by"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """GET /api/v1/rankings/playback."""
    try:
        with _client_with_optional_auth() as client:
            env = client.ranking_playback(period, filter_by=filter_by)
            data = env.data or {}
            if as_json:
                dump_json(data)
            else:
                print_movies_table(_movies_list(data))
    except Exception as e:
        _handle(e)


@queue_app.command("list")
def queue_list(
    page: int = typer.Option(1, "--page"),
    status: str = typer.Option(
        "want_watch", "--status", help="want_watch|watched|want|reviewed"
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """想看/看过队列 GET /api/v2/users/review_movies."""
    from moviedb.services import queue_list as svc_queue_list

    try:
        with _client_with_optional_auth() as client:
            result = svc_queue_list(
                client, status=status, page=page, require_auth=True
            )
            if as_json:
                _emit_or_handle(result, as_json=True)
                return
            _emit_or_handle(result, as_json=False)
            items = (result.data or {}).get("items") or []
            print_movies_table(items)
    except Exception as e:
        _handle(e)


@queue_app.command("random")
def queue_random(
    n: int = typer.Option(1, "--n", "-n", help="sample size"),
    status: str = typer.Option("want_watch", "--status"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Random pick from want_watch (page 1 pool)."""
    import random

    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            env = client.review_movies(status=status, page=1)
            movies = _movies_list(env.data)
            if not movies:
                typer.echo("(queue empty)")
                raise typer.Exit(0)
            k = max(1, min(n, len(movies)))
            picked = random.sample(movies, k)
            if as_json:
                dump_json({"movies": picked, "count": len(picked)})
            else:
                print_movies_table(picked)
    except Exception as e:
        _handle(e)


@queue_app.command("add")
def queue_add(ref: str) -> None:
    """Alias: movie want."""
    movie_want(ref)


@queue_app.command("remove")
def queue_remove(
    ref: str,
    review_id: str | None = typer.Option(
        None, "--review-id", help="omit to auto from movie.review"
    ),
) -> None:
    """Remove mark: delete review (auto id from detail if omitted)."""
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            mid = Resolver(client).movie(ref)
            rid = review_id
            if not rid:
                env = client.movie(mid)
                movie = (env.data or {}).get("movie") if isinstance(env.data, dict) else None
                rev = None
                if isinstance(movie, dict):
                    rev = movie.get("review")
                if not isinstance(rev, dict) and isinstance(env.data, dict):
                    rev = env.data.get("review")
                if isinstance(rev, dict):
                    rid = str(rev.get("id") or "") or None
            if not rid:
                typer.echo("no review on movie; pass --review-id", err=True)
                raise typer.Exit(2)
            client.delete_review(mid, rid)
            ok(f"queue-remove {mid} review={rid}")
    except Exception as e:
        _handle(e)


@app.command("history")
def history_cmd(
    page: int = typer.Option(1, "--page"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """最近浏览 GET /api/v1/users/recent_viewed."""
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            env = client.recent_viewed(page=page)
            data = env.data or {}
            if as_json:
                dump_json(data)
            else:
                print_movies_table(_movies_list(data))
    except Exception as e:
        _handle(e)


@app.command("tags")
def tags_cmd(
    type_: int = typer.Option(0, "--type", "-t", help="0有码 1无码 2欧美 3FC2"),
) -> None:
    try:
        with _client_with_optional_auth() as client:
            env = client.tags(type_=type_)
            dump_json(env.data)
    except Exception as e:
        _handle(e)


@app.command("backup-domains")
def backup_domains_cmd() -> None:
    """Decrypt startup backup_domains_data (DomainEntity)."""
    try:
        from moviedb.backup_domains import decrypt_backup_domains

        with _client_with_optional_auth() as client:
            env = client.startup()
            blob = (env.data or {}).get("backup_domains_data")
            if not blob:
                typer.echo("no backup_domains_data", err=True)
                raise typer.Exit(2)
            dump_json(decrypt_backup_domains(blob))
    except Exception as e:
        _handle(e)


@magnet_app.command("search")
def magnet_search(
    q: str = typer.Argument(...),
    page: int = typer.Option(1, "--page"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    try:
        from moviedb.magnets import magnet_uri, magnets_from_data

        with _client_with_optional_auth() as client:
            env = client.search_magnet(q, page=page)
            data = env.data or {}
            mags = magnets_from_data(data)
            if as_json:
                dump_json(data)
                return
            for m in mags:
                h = m.get("hash") or ""
                title = m.get("title") or m.get("name") or ""
                size = m.get("size") or ""
                typer.echo(f"{h}\t{size}\t{title}")
                u = magnet_uri(m)
                if u:
                    typer.echo(f"  {u}")
    except Exception as e:
        _handle(e)


@app.command("feed")
def feed_cmd(
    per_actor: int = typer.Option(3, "--per-actor"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Aggregate: favorites new works + rank daily + queue count."""
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            resolver = Resolver(client)
            # favorites
            env_a = client.collected_actors(page=1)
            data_a = env_a.data or {}
            actors = []
            if isinstance(data_a, dict):
                actors = data_a.get("actors") or data_a.get("collected_actors") or []
            fav_movies: list[dict[str, Any]] = []
            seen: set[str] = set()
            for a in actors[:20]:
                if not isinstance(a, dict) or not a.get("id"):
                    continue
                batch = run_works(
                    client,
                    resolver,
                    WorksQuery(
                        actors=[str(a["id"])],
                        sort="release",
                        order="desc",
                        limit=per_actor,
                    ),
                )
                for m in batch:
                    mid = str(m.get("id") or "")
                    if mid and mid not in seen:
                        seen.add(mid)
                        m = dict(m)
                        m["_actor"] = a.get("name")
                        fav_movies.append(m)
            fav_movies.sort(
                key=lambda m: str(m.get("release_date") or ""), reverse=True
            )
            rank = client.rankings(type_="censored", period="daily")
            rank_movies = _movies_list(rank.data)[:10]
            qenv = client.review_movies("want_watch", page=1)
            qmovies = _movies_list(qenv.data)
            payload = {
                "favorites_new": fav_movies[:30],
                "rank_daily": rank_movies,
                "queue_count_page1": len(qmovies),
            }
            if as_json:
                dump_json(payload)
                return
            typer.echo(f"== queue(page1) {len(qmovies)} ==")
            typer.echo("== favorites new ==")
            print_movies_table(fav_movies[:15])
            typer.echo("== rank daily ==")
            print_movies_table(rank_movies)
    except Exception as e:
        _handle(e)


@app.command("export")
def export_cmd(
    output: Path = typer.Option(..., "--output", "-o"),
) -> None:
    try:
        from moviedb.export_data import export_snapshot, write_export

        with _client_with_optional_auth() as client:
            _require_auth(client)
            snap = export_snapshot(client)
            path = write_export(output, snap)
            ok(f"export {path}")
    except Exception as e:
        _handle(e)


@app.command("import")
def import_cmd(
    path: Path = typer.Argument(...),
    actors: bool = typer.Option(True, "--actors/--no-actors"),
    want: bool = typer.Option(True, "--want/--no-want"),
    yes: bool = typer.Option(False, "--yes", help="confirm write-back"),
) -> None:
    if not yes:
        typer.echo("refusing import without --yes", err=True)
        raise typer.Exit(2)
    try:
        from moviedb.export_data import import_snapshot, load_export

        snap = load_export(path)
        with _client_with_optional_auth() as client:
            _require_auth(client)
            stats = import_snapshot(client, snap, actors=actors, want=want)
            dump_json(stats)
    except Exception as e:
        _handle(e)


@config_app.command("show")
def config_show() -> None:
    from moviedb.config_store import load_config

    dump_json(load_config())


@config_app.command("set")
def config_set_cmd(
    key: str = typer.Argument(..., help="dot key e.g. qb.url"),
    value: str = typer.Argument(...),
) -> None:
    from moviedb.config_store import config_set, load_config, save_config

    cfg = load_config()
    config_set(cfg, key, value)
    path = save_config(cfg)
    ok(f"config {key}={value} -> {path}")


@config_app.command("exclude-actor")
def config_exclude_actor(
    ref: str,
    remove: bool = typer.Option(False, "--remove"),
) -> None:
    from moviedb.config_store import add_exclude, load_config, remove_exclude, save_config

    cfg = load_config()
    if remove:
        remove_exclude(cfg, "actor", ref)
    else:
        add_exclude(cfg, "actor", ref)
    save_config(cfg)
    ok(f"exclude-actor {'remove' if remove else 'add'} {ref}")


@config_app.command("exclude-tag")
def config_exclude_tag(
    ref: str,
    remove: bool = typer.Option(False, "--remove"),
) -> None:
    from moviedb.config_store import add_exclude, load_config, remove_exclude, save_config

    cfg = load_config()
    if remove:
        remove_exclude(cfg, "tag", ref)
    else:
        add_exclude(cfg, "tag", ref)
    save_config(cfg)
    ok(f"exclude-tag {'remove' if remove else 'add'} {ref}")


@db_app.command("scan")
def db_scan(path: Path = typer.Argument(..., help="media root")) -> None:
    from moviedb.db import connect, scan_path, status

    conn = connect()
    n = scan_path(conn, path)
    st = status(conn)
    ok(f"scan upserted={n} files={st['files']} numbers={st['numbers']}")


@db_app.command("status")
def db_status_cmd() -> None:
    from moviedb.db import connect, status

    dump_json(status(connect()))


@db_app.command("gc")
def db_gc_cmd() -> None:
    from moviedb.db import connect, gc_missing

    n = gc_missing(connect())
    ok(f"gc removed={n}")


@app.command("sync")
def sync_cmd(
    per_actor: int = typer.Option(20, "--per-actor"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Refresh favorites watermark; print new releases since last sync."""
    try:
        from moviedb.db import connect, get_cursor, set_cursor

        conn = connect()
        with _client_with_optional_auth() as client:
            _require_auth(client)
            resolver = Resolver(client)
            env = client.collected_actors(page=1)
            data = env.data or {}
            actors = []
            if isinstance(data, dict):
                actors = data.get("actors") or data.get("collected_actors") or []
            new_movies: list[dict[str, Any]] = []
            for a in actors:
                if not isinstance(a, dict):
                    continue
                aid = str(a.get("id") or "")
                if not aid:
                    continue
                cursor = get_cursor(conn, aid) or ""
                batch = run_works(
                    client,
                    resolver,
                    WorksQuery(
                        actors=[aid],
                        sort="release",
                        order="desc",
                        limit=per_actor,
                        since=cursor,
                        all_pages=False,
                    ),
                )
                # update cursor to newest
                if batch:
                    newest = str(batch[0].get("release_date") or batch[0].get("date") or "")[:10]
                    if newest:
                        set_cursor(conn, aid, newest)
                    for m in batch:
                        # exclude equal-to-cursor if exact
                        rd = str(m.get("release_date") or "")[:10]
                        if cursor and rd <= cursor:
                            continue
                        m = dict(m)
                        m["_actor_id"] = aid
                        m["_actor_name"] = a.get("name")
                        new_movies.append(m)
                elif not cursor:
                    set_cursor(conn, aid, "1970-01-01")
            new_movies.sort(
                key=lambda m: str(m.get("release_date") or ""), reverse=True
            )
            if as_json:
                dump_json({"new": new_movies, "count": len(new_movies)})
            else:
                typer.echo(f"new={len(new_movies)}")
                print_movies_table(new_movies)
    except Exception as e:
        _handle(e)


@report_app.command("daily")
def report_daily() -> None:
    """Short daily: rank head + queue count + sync new count."""
    try:
        with _client_with_optional_auth() as client:
            _require_auth(client)
            rank = _movies_list(client.rankings(period="daily").data)[:5]
            qn = len(_movies_list(client.review_movies("want_watch").data))
            typer.echo(f"queue_page1={qn}")
            typer.echo("rank_daily_top5:")
            print_movies_table(rank)
    except Exception as e:
        _handle(e)


@report_app.command("health")
def report_health() -> None:
    """want_watch without magnets vs owned missing magnets (best-effort)."""
    try:
        from moviedb.db import connect, owned_numbers
        from moviedb.magnets import magnets_from_data

        owned = owned_numbers(connect())
        with _client_with_optional_auth() as client:
            _require_auth(client)
            want = _movies_list(client.review_movies("want_watch", page=1).data)
            no_magnet = 0
            for m in want[:30]:
                mid = str(m.get("id") or "")
                if not mid:
                    continue
                try:
                    mags = magnets_from_data(client.magnets(mid).data)
                except Exception:
                    mags = []
                if not mags:
                    no_magnet += 1
            typer.echo(f"owned_numbers={len(owned)}")
            typer.echo(f"want_page1={len(want)} no_magnet_sampled={no_magnet}/min(30,{len(want)})")
    except Exception as e:
        _handle(e)


@download_app.command("push")
def download_push(
    ref: str = typer.Argument(..., help="movie id/number or magnet URI"),
    client_name: str = typer.Option("qb", "--client"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """Push best magnet to qBittorrent WebUI (config qb.*)."""
    try:
        from moviedb.config_store import load_config
        from moviedb.download_qb import qb_add_magnet, qb_login
        from moviedb.magnets import (
            magnet_uri,
            magnets_from_data,
            pick_best_magnet,
        )

        if client_name != "qb":
            typer.echo("only --client qb supported", err=True)
            raise typer.Exit(2)
        magnet = ref if ref.startswith("magnet:") else ""
        if not magnet:
            with _client_with_optional_auth() as client:
                mid = Resolver(client).movie(ref)
                mags = magnets_from_data(client.magnets(mid).data)
                best = pick_best_magnet(mags)
                magnet = magnet_uri(best)
                if not magnet:
                    typer.echo("no magnet", err=True)
                    raise typer.Exit(2)
        if dry_run:
            typer.echo(magnet)
            return
        cfg = load_config()
        qb = cfg.get("qb") or {}
        qc = qb_login(
            str(qb.get("url") or "http://127.0.0.1:8080"),
            str(qb.get("user") or "admin"),
            str(qb.get("password") or ""),
        )
        try:
            qb_add_magnet(
                qc,
                magnet,
                category=str(qb.get("category") or ""),
                savepath=str(qb.get("savepath") or ""),
            )
        finally:
            qc.close()
        ok(f"download push {magnet[:60]}...")
    except Exception as e:
        _handle(e)


@scrape_app.command("nfo")
def scrape_nfo_cmd(
    ref: str,
    output: Path = typer.Option(..., "--output", "-o", help="output dir"),
    no_poster: bool = typer.Option(False, "--no-poster"),
) -> None:
    try:
        from moviedb.scrape_nfo import export_nfo

        with _client_with_optional_auth() as client:
            mid = Resolver(client).movie(ref)
            result = export_nfo(client, mid, output, with_poster=not no_poster)
            dump_json(result)
    except Exception as e:
        _handle(e)


@auth_app.command("status")
def auth_status() -> None:
    from moviedb.session import DEFAULT_AUTH_PATH, load_auth

    st = load_auth()
    if not st:
        typer.echo("not logged in")
        raise typer.Exit(1)
    dump_json(
        {
            "username": st.username,
            "saved_at": st.saved_at,
            "path": str(DEFAULT_AUTH_PATH),
            "token_prefix": (st.token[:12] + "...") if st.token else "",
        }
    )


@auth_app.command("list")
def auth_list() -> None:
    """Single-profile for now; lists default auth if present."""
    auth_status()


@app.command("logout")
def logout_cmd() -> None:
    from moviedb.session import DEFAULT_AUTH_PATH

    if DEFAULT_AUTH_PATH.is_file():
        DEFAULT_AUTH_PATH.unlink()
        ok("logout")
    else:
        typer.echo("already logged out")


@app.command("serve")
def serve_cmd(
    host: str = typer.Option("127.0.0.1", "--host", help="0.0.0.0 for public"),
    port: int = typer.Option(8787, "--port"),
    token: str | None = typer.Option(
        None, "--token", envvar="MOVIEDB_UI_TOKEN", help="UI access token"
    ),
    allow_open: bool = typer.Option(
        False, "--allow-open", help="allow non-local without token (unsafe)"
    ),
) -> None:
    """Read-only Web UI + API."""
    from moviedb.webapp import run_server

    if host not in {"127.0.0.1", "localhost", "::1"} and not token and not allow_open:
        typer.echo(
            "public bind requires --token / MOVIEDB_UI_TOKEN (or --allow-open)",
            err=True,
        )
        raise typer.Exit(2)
    typer.echo(f"serving http://{host}:{port}/  token={'set' if token else 'off'}")
    run_server(host=host, port=port, ui_token=token, allow_open=allow_open)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
