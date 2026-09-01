"""Web /api foundation routes share CLI envelope via services."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from moviedb.contract import (
    CODE_AMBIGUOUS,
    CODE_AUTH_REQUIRED,
    CODE_VALIDATION,
    fail_result,
    ok_result,
)
from moviedb.webapp import create_app

_TOKEN = "t"


def _client() -> TestClient:
    return TestClient(create_app(ui_token=_TOKEN, allow_open=True))


def _get(path: str, **kwargs):
    return _client().get(path, headers={"X-UI-Token": _TOKEN}, **kwargs)


def test_movie_get_returns_envelope():
    result = ok_result(
        "movie.get",
        {"movie": {"id": "m1", "number": "X-1"}, "id": "m1", "number": "X-1"},
        meta={"source": "remote"},
    )
    with patch("moviedb.services.movie_get", return_value=result):
        r = _get("/api/movie/X-1")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["action"] == "movie.get"
    assert body["data"]["number"] == "X-1"
    assert body["error"] is None
    assert "meta" in body


def test_works_forwards_list_id():
    result = ok_result(
        "works.list",
        {"movies": [], "count": 0, "filter": {"list": "AzWRXP"}},
        meta={"source": "remote"},
    )
    with patch("moviedb.services.works_list", return_value=result) as mock_w:
        r = _get("/api/works", params={"list": "AzWRXP"})
    assert r.status_code == 200
    q = mock_w.call_args[0][1]
    assert q.list_id == "AzWRXP"


def test_works_forwards_maker():
    result = ok_result(
        "works.list",
        {"movies": [], "count": 0, "filter": {"maker": "7R"}},
        meta={"source": "remote"},
    )
    with patch("moviedb.services.works_list", return_value=result) as mock_w:
        r = _get("/api/works", params={"maker": "7R"})
    assert r.status_code == 200
    q = mock_w.call_args[0][1]
    assert q.maker == "7R"


def test_works_returns_envelope_and_forwards_subset():
    result = ok_result(
        "works.list",
        {
            "movies": [{"id": "a", "number": "X-1", "title": "t"}],
            "count": 1,
            "filter": {"zone": "uncensored"},
        },
        meta={"source": "remote", "page": 2, "limit": 10},
    )
    with patch("moviedb.services.works_list", return_value=result) as mock_w:
        r = _get(
            "/api/works",
            params=[
                ("actor", "A1"),
                ("tag", "制服"),
                ("zone", "uncensored"),
                ("sort", "score"),
                ("page", "2"),
                ("limit", "10"),
                ("since", "2024-01-01"),
            ],
        )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["action"] == "works.list"
    assert body["data"]["count"] == 1
    q = mock_w.call_args[0][1]
    assert q.actors == ["A1"]
    assert q.tags == ["制服"]
    assert q.zone == "uncensored"
    assert q.sort == "score"
    assert q.page == 2
    assert q.limit == 10
    assert q.since == "2024-01-01"


def test_queue_auth_required_403_envelope():
    result = fail_result("queue.list", CODE_AUTH_REQUIRED, "login required")
    with patch("moviedb.services.queue_list", return_value=result):
        r = _get("/api/queue")
    assert r.status_code == 403
    body = r.json()
    assert body["ok"] is False
    assert body["action"] == "queue.list"
    assert body["error"]["code"] == "auth_required"


def test_movie_ambiguous_409():
    result = fail_result(
        "movie.get", CODE_AMBIGUOUS, "many", candidates=[{"id": "1"}]
    )
    with patch("moviedb.services.movie_get", return_value=result):
        r = _get("/api/movie/XX")
    assert r.status_code == 409
    assert r.json()["error"]["candidates"][0]["id"] == "1"


def test_tag_search_route():
    result = ok_result(
        "tag.search",
        {
            "movies": [],
            "count": 0,
            "query": ["制服"],
            "mode": "all",
            "canons": ["制服"],
        },
        meta={"source": "local"},
    )
    with (
        patch("moviedb.db.connect", return_value=MagicMock()),
        patch("moviedb.services.tag_search", return_value=result) as mock_t,
    ):
        r = _get(
            "/api/tag/search",
            params=[("t", "制服"), ("match", "all"), ("limit", "20")],
        )
    assert r.status_code == 200
    body = r.json()
    assert body["action"] == "tag.search"
    assert body["meta"]["source"] == "local"
    assert mock_t.call_args.kwargs["mode"] == "all"
    assert mock_t.call_args.kwargs["limit"] == 20
    assert mock_t.call_args[0][1] == ["制服"]


def test_tag_search_validation_400():
    result = fail_result("tag.search", CODE_VALIDATION, "need at least one tag")
    with (
        patch("moviedb.db.connect", return_value=MagicMock()),
        patch("moviedb.services.tag_search", return_value=result),
    ):
        r = _get("/api/tag/search")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "validation"


def test_top_route():
    result = ok_result(
        "top.list",
        {"movies": [], "count": 0, "year": "2026"},
        meta={"source": "remote", "year": "2026"},
    )
    with patch("moviedb.services.top_list", return_value=result) as mock_t:
        r = _get("/api/top", params={"year": "2026", "page": "1"})
    assert r.status_code == 200
    assert r.json()["action"] == "top.list"
    assert mock_t.call_args.kwargs["year"] == "2026"
    assert mock_t.call_args.kwargs["page"] == 1


def test_favorites_index_route_auth():
    result = fail_result("favorites.index", CODE_AUTH_REQUIRED, "login required")
    with patch("moviedb.services.favorites_index", return_value=result):
        r = _get("/api/favorites")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "auth_required"


def test_favorites_works_route_auth():
    result = fail_result("favorites.works", CODE_AUTH_REQUIRED, "login required")
    with patch("moviedb.services.favorites_works", return_value=result):
        r = _get("/api/favorites/works")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "auth_required"


def test_play_sources_route():
    payload = {
        "ok": True,
        "number": "FC2-PPV-1",
        "slug": "fc2-ppv-1",
        "uncensored": True,
        "sources": [
            {"name": "Jable", "url": "https://jable.tv/videos/fc2-ppv-1/", "kind": "stream"}
        ],
        "movie_id": "m1",
    }
    with patch("moviedb.webapp.Resolver") as R:
        R.return_value.movie.return_value = "m1"
        with patch("moviedb.webapp._client") as mc:
            client = MagicMock()
            client.__enter__ = MagicMock(return_value=client)
            client.__exit__ = MagicMock(return_value=False)
            client.movie.return_value = MagicMock(
                data={"movie": {"number": "FC2-PPV-1", "id": "m1"}}
            )
            mc.return_value = client
            r = _get("/api/movie/FC2-PPV-1/sources")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["sources"][0]["name"] == "Jable"


def test_magnets_envelope():
    result = ok_result(
        "movie.magnets",
        {
            "magnets": [{"hash": "abc", "magnet": "magnet:?xt=urn:btih:abc"}],
            "count": 1,
            "id": "m1",
        },
        meta={"source": "remote"},
    )
    with patch("moviedb.services.movie_magnets", return_value=result):
        r = _get("/api/movie/X-1/magnets")
    assert r.status_code == 200
    body = r.json()
    assert body["action"] == "movie.magnets"
    assert body["data"]["magnets"][0]["magnet"].startswith("magnet:")
