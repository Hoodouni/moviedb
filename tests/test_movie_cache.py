"""Local movie detail cache + tag search."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from moviedb.client import JavdbClient
from moviedb.db import (
    cache_movie_detail,
    connect,
    count_cached_movies,
    search_by_canons,
    status,
)
from moviedb.tag_canon import canonize_movie_tags


def _detail_payload(mid: str, number: str, title: str, tag_names: list[str]) -> dict:
    return {
        "success": 1,
        "data": {
            "movie": {
                "id": mid,
                "number": number,
                "title": title,
                "release_date": "2024-01-01",
                "score": 4.2,
                "has_cnsub": True,
                "magnets_count": 3,
                "tags": [{"id": str(i), "name": n} for i, n in enumerate(tag_names)],
                "actors": [{"id": "A1", "name": "actor"}],
            }
        },
    }


def test_cache_movie_and_search_and(tmp_path: Path):
    conn = connect(tmp_path / "lib.db")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/movies/m1"):
            return httpx.Response(
                200,
                json=_detail_payload("m1", "SSNI-520", "t1", ["校服", "高中女生", "及膝袜"]),
            )
        if request.url.path.endswith("/movies/m2"):
            return httpx.Response(
                200,
                json=_detail_payload("m2", "LAFBD-41", "t2", ["背後插入", "中出", "店長推薦"]),
            )
        if request.url.path.endswith("/movies/m3"):
            return httpx.Response(
                200,
                json=_detail_payload("m3", "X-1", "t3", ["口球", "制服"]),
            )
        return httpx.Response(404, json={"success": 0})

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        for mid in ("m1", "m2", "m3"):
            env = c.movie(mid)
            movie = (env.data or {})["movie"]
            cache_movie_detail(conn, movie)

    assert count_cached_movies(conn) == 3

    # 制服 ≈ 校服；后入 ≈ 背後插入 — not on same movie
    hits = search_by_canons(conn, ["制服", "后入"], mode="all")
    assert hits == []

    hits = search_by_canons(conn, ["制服"], mode="all")
    ids = {h["id"] for h in hits}
    assert ids == {"m1", "m3"}

    hits = search_by_canons(conn, ["后入"], mode="all")
    assert [h["id"] for h in hits] == ["m2"]

    hits = search_by_canons(conn, ["口球", "制服"], mode="all")
    assert [h["id"] for h in hits] == ["m3"]

    hits = search_by_canons(conn, ["口球", "后入"], mode="any")
    assert {h["id"] for h in hits} == {"m2", "m3"}


def test_cache_upsert_replaces_tags(tmp_path: Path):
    conn = connect(tmp_path / "lib.db")
    movie = {
        "id": "x",
        "number": "A-1",
        "title": "old",
        "tags": [{"name": "制服"}],
    }
    cache_movie_detail(conn, movie)
    movie2 = {
        "id": "x",
        "number": "A-1",
        "title": "new",
        "tags": [{"name": "口球"}],
    }
    cache_movie_detail(conn, movie2)
    assert count_cached_movies(conn) == 1
    assert search_by_canons(conn, ["制服"]) == []
    assert [h["title"] for h in search_by_canons(conn, ["口球"])] == ["new"]


def test_canonize_movie_tags_helper():
    tags = [{"name": "背後插入"}, {"name": "人氣標題"}, {"name": "制服"}]
    c = canonize_movie_tags(tags)
    assert "制服" in c
    assert match_has_doggy(c)


def match_has_doggy(c: set[str]) -> bool:
    from moviedb.tag_canon import match_canons

    return match_canons(c, ["後入"], mode="all")


def test_cache_movie_with_plot_and_title_en_roundtrip(tmp_path: Path):
    conn = connect(tmp_path / "lib.db")
    movie = {
        "id": "e1",
        "number": "SSNI-520",
        "title": "日文标题",
        "tags": [{"name": "制服"}],
        "plot": "English plot summary about the movie.",
        "plot_source": "javdatabase",
        "title_en": "English Title Here",
        "enrich_sources": ["javdatabase"],
        "unmapped_genres": ["Nymphomaniac"],
    }
    cache_movie_detail(conn, movie)
    row = conn.execute("SELECT * FROM movies WHERE id=?", ("e1",)).fetchone()
    assert row is not None
    assert row["plot"] == "English plot summary about the movie."
    assert row["plot_source"] == "javdatabase"
    assert row["title_en"] == "English Title Here"
    assert row["enriched_at"] is not None
    enrich = json.loads(row["enrich_json"])
    assert enrich["enrich_sources"] == ["javdatabase"]
    assert enrich["unmapped_genres"] == ["Nymphomaniac"]
    st = status(conn)
    assert st["movies_with_plot"] == 1


def test_cache_movie_without_enrich_fields(tmp_path: Path):
    """旧路径：无 plot/title_en 仍可 cache。"""
    conn = connect(tmp_path / "lib.db")
    movie = {
        "id": "plain1",
        "number": "A-1",
        "title": "plain",
        "tags": [{"name": "制服"}],
    }
    mid = cache_movie_detail(conn, movie)
    assert mid == "plain1"
    row = conn.execute("SELECT * FROM movies WHERE id=?", ("plain1",)).fetchone()
    assert row["title"] == "plain"
    assert row["plot"] is None
    assert row["title_en"] is None
    assert row["enrich_json"] is None
    assert row["enriched_at"] is None
    assert count_cached_movies(conn) == 1
    st = status(conn)
    assert st["movies_with_plot"] == 0


def test_cache_without_enrich_preserves_existing_plot(tmp_path: Path):
    """再次 cache 无 enrich 字段时不抹掉已有 plot。"""
    conn = connect(tmp_path / "lib.db")
    cache_movie_detail(
        conn,
        {
            "id": "keep1",
            "number": "B-1",
            "title": "t",
            "tags": [],
            "plot": "keep me",
            "title_en": "Keep EN",
            "plot_source": "javdatabase",
        },
    )
    cache_movie_detail(
        conn,
        {
            "id": "keep1",
            "number": "B-1",
            "title": "t2",
            "tags": [{"name": "制服"}],
        },
    )
    row = conn.execute("SELECT * FROM movies WHERE id=?", ("keep1",)).fetchone()
    assert row["title"] == "t2"
    assert row["plot"] == "keep me"
    assert row["title_en"] == "Keep EN"
    assert row["plot_source"] == "javdatabase"
    assert row["enriched_at"] is not None
