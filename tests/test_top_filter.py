"""Tests for top pagination, works --top meta, and top detail-tag filter."""

from __future__ import annotations

import httpx
from typer.testing import CliRunner

from moviedb.client import JavdbClient
from moviedb.cli import app
from moviedb.resolve import Resolver
from moviedb.works import (
    WorksQuery,
    expand_tag_names,
    fetch_top_movies,
    filter_top_by_detail_tags,
    run_works,
    tags_match_movie,
)

runner = CliRunner()


def _movie(mid: str, ranking: int, number: str | None = None) -> dict:
    return {
        "id": mid,
        "ranking": ranking,
        "number": number or f"N-{ranking}",
        "title": f"t{mid}",
        "release_date": "2024-01-01",
    }


def test_fetch_top_movies_paginates_page_size_10():
    """Regress: must not stop after first page when page size is 10 (<20)."""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert "/movies/top" in request.url.path
        page = int(request.url.params.get("page", "1"))
        calls.append(page)
        if page > 3:
            return httpx.Response(200, json={"success": 1, "data": {"movies": []}})
        start = (page - 1) * 10
        movies = [_movie(f"id{i}", i + 1) for i in range(start, start + 10)]
        return httpx.Response(
            200, json={"success": 1, "data": {"movies": movies, "current_page": page}}
        )

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        movies = fetch_top_movies(c, year="all", max_pages=10, workers=4)

    assert len(movies) == 30
    assert movies[0]["id"] == "id0"
    assert movies[-1]["id"] == "id29"
    assert 1 in calls and 2 in calls and 3 in calls


def test_run_works_top_intersect_uses_full_top_and_meta():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "/movies/top" in path:
            page = int(request.url.params.get("page", "1"))
            if page == 1:
                movies = [_movie(f"t{i}", i) for i in range(1, 11)]  # t1..t10
            elif page == 2:
                movies = [_movie(f"t{i}", i) for i in range(11, 21)]  # t11..t20
            else:
                movies = []
            return httpx.Response(200, json={"success": 1, "data": {"movies": movies}})
        if "/movies/tags" in path:
            # pool includes one on page1 top and one on page2 top and one not in top
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "movies": [
                            _movie("t5", 5),
                            _movie("t15", 15),
                            _movie("out", 0),
                        ]
                    },
                },
            )
        return httpx.Response(404, json={"success": 0})

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        r = Resolver(c, tags_doc={"0": {"tags": [{"category": "x", "tags": [{"id": "58", "name": "制服"}]}]}})
        meta: dict = {}
        movies = run_works(
            c,
            r,
            WorksQuery(tags=["58"], zone="censored", top_year="all", all_pages=True),
            meta_out=meta,
        )

    assert sorted(m["id"] for m in movies) == ["t15", "t5"]
    assert meta.get("top_count") == 20
    assert meta.get("pool_before_top") == 3


def test_expand_tag_names_exact_and_approx():
    assert "後入" in expand_tag_names(["後入"], approx=False)
    assert "背後插入" not in expand_tag_names(["後入"], approx=False)
    expanded = expand_tag_names(["後入"], approx=True)
    assert "後入" in expanded and "背後插入" in expanded


def test_tags_match_movie_and_any():
    movie_tags = [{"id": "28", "name": "背後插入"}, {"id": "58", "name": "制服"}]
    assert tags_match_movie(movie_tags, required=["背後插入", "制服"], match="all", approx=False)
    assert not tags_match_movie(movie_tags, required=["後入", "制服"], match="all", approx=False)
    assert tags_match_movie(movie_tags, required=["後入", "制服"], match="all", approx=True)
    assert tags_match_movie(movie_tags, required=["口球", "制服"], match="any", approx=False)


def test_filter_top_by_detail_tags():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "/movies/top" in path:
            page = int(request.url.params.get("page", "1"))
            if page != 1:
                return httpx.Response(200, json={"success": 1, "data": {"movies": []}})
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "movies": [
                            _movie("a", 1, "A-1"),
                            _movie("b", 2, "B-2"),
                            _movie("c", 3, "C-3"),
                        ]
                    },
                },
            )
        if path.endswith("/movies/a"):
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "movie": {
                            "id": "a",
                            "number": "A-1",
                            "title": "jk dog",
                            "tags": [
                                {"id": "58", "name": "制服"},
                                {"id": "28", "name": "背後插入"},
                            ],
                        }
                    },
                },
            )
        if path.endswith("/movies/b"):
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "movie": {
                            "id": "b",
                            "number": "B-2",
                            "title": "jk only",
                            "tags": [{"id": "58", "name": "制服"}],
                        }
                    },
                },
            )
        if path.endswith("/movies/c"):
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "movie": {
                            "id": "c",
                            "number": "C-3",
                            "title": "gag",
                            "tags": [{"id": "357", "name": "口球"}],
                        }
                    },
                },
            )
        return httpx.Response(404, json={"success": 0})

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        hits = filter_top_by_detail_tags(
            c,
            required_tags=["制服", "後入"],
            year=None,
            match="all",
            approx=True,
            workers=2,
        )

    assert [h["id"] for h in hits] == ["a"]
    assert hits[0]["ranking"] == 1
    assert "制服" in hits[0]["matched_tags"]


def test_movie_reviews_accepts_json_flag():
    r = runner.invoke(app, ["movie", "reviews", "--help"])
    assert r.exit_code == 0
    assert "--json" in r.stdout


def test_collected_actors_accepts_json_flag():
    r = runner.invoke(app, ["collected-actors", "--help"])
    assert r.exit_code == 0
    assert "--json" in r.stdout


def test_top_filter_help():
    r = runner.invoke(app, ["top", "filter", "--help"])
    assert r.exit_code == 0
    assert "--tag" in r.stdout
    assert "--approx" in r.stdout
