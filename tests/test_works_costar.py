import httpx

from moviedb.client import JavdbClient
from moviedb.resolve import Resolver
from moviedb.works import WorksQuery, run_works


def test_co_star_intersection():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/actors/A1"):
            return httpx.Response(
                200, json={"success": 1, "data": {"actor": {"id": "A1"}}}
            )
        if path.endswith("/actors/A2"):
            return httpx.Response(
                200, json={"success": 1, "data": {"actor": {"id": "A2"}}}
            )
        if "/movies/tags" in path:
            fb = request.url.params.get("filter_by", "")
            if ":a:A1" in fb:
                movies = [
                    {"id": "shared", "number": "X-1", "release_date": "2024-01-01"},
                    {"id": "only1", "number": "X-2", "release_date": "2024-01-02"},
                ]
            else:
                movies = [
                    {"id": "shared", "number": "X-1", "release_date": "2024-01-01"},
                    {"id": "only2", "number": "X-3", "release_date": "2024-01-03"},
                ]
            return httpx.Response(200, json={"success": 1, "data": {"movies": movies}})
        return httpx.Response(404, json={"success": 0})

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        r = Resolver(c, tags_doc={"0": {"tags": []}})
        movies = run_works(
            c,
            r,
            WorksQuery(actors=["A1", "A2"], co_star=True, zone="censored", limit=20),
        )
    assert [m["id"] for m in movies] == ["shared"]


def test_since_filter():
    def handler(request: httpx.Request) -> httpx.Response:
        if "/actors/A1" in request.url.path:
            return httpx.Response(
                200, json={"success": 1, "data": {"actor": {"id": "A1"}}}
            )
        if "/movies/tags" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "movies": [
                            {"id": "old", "number": "O-1", "release_date": "2020-01-01"},
                            {"id": "new", "number": "N-1", "release_date": "2025-06-01"},
                        ]
                    },
                },
            )
        return httpx.Response(404, json={"success": 0})

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        r = Resolver(c, tags_doc={"0": {"tags": []}})
        movies = run_works(
            c,
            r,
            WorksQuery(actors=["A1"], since="2024-01-01", zone="censored"),
        )
    assert [m["id"] for m in movies] == ["new"]
