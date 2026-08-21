"""Service facade → ToolResult."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import httpx

from moviedb.client import JavdbClient
from moviedb.contract import CODE_AUTH_REQUIRED, CODE_VALIDATION
from moviedb.db import cache_movie_detail, connect
from moviedb.models import ApiEnvelope
from moviedb.services import (
    favorites_index,
    favorites_works,
    movie_get,
    movie_magnets,
    movie_related_lists,
    queue_list,
    tag_search,
    top_list,
    works_list,
)
from moviedb.works import WorksQuery


def test_tag_search_local(tmp_path: Path):
    conn = connect(tmp_path / "lib.db")
    cache_movie_detail(
        conn,
        {
            "id": "m1",
            "number": "SSNI-520",
            "title": "t",
            "tags": [{"name": "校服"}, {"name": "高中女生"}],
        },
    )
    r = tag_search(conn, ["制服", "jk"], mode="all", limit=10)
    assert r.ok
    assert r.action == "tag.search"
    assert r.data["count"] >= 1
    assert r.data["movies"][0]["id"] == "m1"
    assert r.meta["source"] == "local"


def test_tag_search_validation():
    r = tag_search(MagicMock(), [], mode="all")
    assert not r.ok
    assert r.error["code"] == CODE_VALIDATION


def test_movie_related_lists_uses_name_as_title():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "/lists/related" in path:
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "lists": [
                            {
                                "id": "AzWRXP",
                                "name": "巨乳骚妈",
                                "movies_count": 387,
                                "views_count": 2806,
                                "collections_count": 88,
                                "description": None,
                            }
                        ]
                    },
                },
            )
        if "/search" in path:
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "movies": [
                            {"id": "mid1", "number": "X-1", "title": "t"}
                        ]
                    },
                },
            )
        return httpx.Response(404, json={"success": 0})

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        r = movie_related_lists(c, "X-1")
    assert r.ok, r.to_dict()
    assert r.action == "movie.lists"
    assert r.data["lists"][0]["id"] == "AzWRXP"
    assert r.data["lists"][0]["name"] == "巨乳骚妈"
    assert r.data["lists"][0]["movies_count"] == 387


def test_queue_list_auth_required():
    client = MagicMock()
    client.token = None
    r = queue_list(client, status="want_watch", page=1)
    assert not r.ok
    assert r.error["code"] == CODE_AUTH_REQUIRED
    assert r.exit_code() == 2


def test_movie_get_mock():
    detail = {
        "success": 1,
        "data": {
            "movie": {
                "id": "mid1",
                "number": "SSNI-520",
                "title": "hello",
                "release_date": "2019-01-01",
                "tags": [{"name": "SM"}, {"name": "单体作品"}],
            }
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/movies/mid1") or "/movies/mid1" in path:
            return httpx.Response(200, json=detail)
        if "/search" in path or path.endswith("/movies"):
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "movies": [
                            {
                                "id": "mid1",
                                "number": "SSNI-520",
                                "title": "hello",
                            }
                        ]
                    },
                },
            )
        return httpx.Response(404, json={"success": 0})

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        r = movie_get(c, "SSNI-520")
    assert r.ok, r.to_dict()
    assert r.action == "movie.get"
    assert r.data["movie"]["number"] == "SSNI-520"
    assert "sm" in r.data["movie"]["tags_canon"] or "单体" in r.data["movie"]["tags_canon"]


def test_works_list_mock():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "success": 1,
                "data": {
                    "movies": [
                        {
                            "id": "a",
                            "number": "X-1",
                            "title": "t",
                            "release_date": "2024-01-01",
                        }
                    ]
                },
            },
        )

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        r = works_list(
            c,
            WorksQuery(tags=[], zone="censored", page=1, limit=5),
            filter_echo={"zone": "censored"},
        )
    assert r.ok
    assert r.action == "works.list"
    assert r.data["count"] == 1
    assert r.data["movies"][0]["number"] == "X-1"
    assert r.data["filter"]["zone"] == "censored"


def test_top_list_auth():
    client = MagicMock()
    client.token = None
    r = top_list(client, year="2026", page=1)
    assert not r.ok
    assert r.error["code"] == CODE_AUTH_REQUIRED


def test_favorites_works_auth():
    client = MagicMock()
    client.token = None
    r = favorites_works(client)
    assert not r.ok
    assert r.error["code"] == CODE_AUTH_REQUIRED


def test_favorites_index_splits_actors_and_lists():
    client = MagicMock()
    client.token = None
    r = favorites_index(client)
    assert not r.ok
    assert r.error["code"] == CODE_AUTH_REQUIRED

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/collected_actors"):
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "actors": [
                            {
                                "id": "neWv6",
                                "name": "水端麻美",
                                "type": 0,
                                "videos_count": 362,
                            }
                        ]
                    },
                },
            )
        if request.url.path.endswith("/collected_lists"):
            assert request.url.params.get("sort_by") == "created"
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "lists": [
                            {"id": "AzWRXP", "name": "收藏来的片单", "movies_count": 3}
                        ]
                    },
                },
            )
        if request.url.path.endswith("/lists/simple"):
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "lists": [
                            {
                                "id": "1BYern",
                                "name": "巨乳骚妈",
                                "movies_count": 12,
                            }
                        ]
                    },
                },
            )
        return httpx.Response(404, json={"success": 0})

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        c.set_token("t")
        r = favorites_index(c)
    assert r.ok, r.to_dict()
    assert r.action == "favorites.index"
    assert r.data["actors"][0]["name"] == "水端麻美"
    names = {x["name"] for x in r.data["lists"]}
    assert "巨乳骚妈" in names
    assert "收藏来的片单" in names
    assert "movies" not in r.data


def test_favorites_works_merges_per_actor():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "/actors/" in path and not path.endswith("/collected_actors"):
            aid = path.rstrip("/").rsplit("/", 1)[-1]
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {"actor": {"id": aid, "name": aid}},
                },
            )
        if path.endswith("/collected_actors"):
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "actors": [
                            {"id": "A1", "name": "甲"},
                            {"id": "A2", "name": "乙"},
                        ]
                    },
                },
            )
        if "/movies/tags" in path:
            fb = request.url.params.get("filter_by", "")
            mid = "m1" if ":a:A1" in fb else "m2"
            num = "X-1" if mid == "m1" else "Y-2"
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "movies": [
                            {
                                "id": mid,
                                "number": num,
                                "title": "t",
                                "release_date": "2024-01-02"
                                if mid == "m1"
                                else "2024-02-01",
                            }
                        ]
                    },
                },
            )
        return httpx.Response(200, json={"success": 0})

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        c.set_token("t")
        r = favorites_works(c, zone="censored", per_actor=1)
    assert r.ok, r.to_dict()
    assert r.action == "favorites.works"
    assert r.data["count"] == 2
    assert r.data["movies"][0]["number"] == "Y-2"
    assert {a["id"] for a in r.data["actors"]} == {"A1", "A2"}


def test_movie_magnets_adds_uri():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "/magnets" in path:
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "magnets": [
                            {"hash": "abc123", "name": "X-1", "cnsub": 1}
                        ]
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "success": 1,
                "data": {
                    "movies": [{"id": "mid1", "number": "X-1", "title": "t"}]
                },
            },
        )

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        r = movie_magnets(c, "X-1")
    assert r.ok, r.to_dict()
    mag = r.data["magnets"][0]
    assert mag["magnet"].startswith("magnet:?xt=urn:btih:abc123")
