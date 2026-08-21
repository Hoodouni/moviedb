import httpx

from moviedb.client import JavdbClient
from moviedb.resolve import Resolver
from moviedb.works import WorksQuery, run_works


def test_run_works_entity_actor():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        path = request.url.path
        if path.endswith("/actors/A5yq"):
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {"actor": {"id": "A5yq", "name": "test"}},
                },
            )
        if "/movies/tags" in path:
            assert request.url.params["filter_by"] == "0:a:A5yq:s::"
            assert request.url.params["filter_by_tags"] == "17"
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "movies": [
                            {
                                "id": "ZY5eq",
                                "number": "SSIS-001",
                                "title": "x",
                                "release_date": "2021-01-01",
                            }
                        ]
                    },
                },
            )
        return httpx.Response(200, json={"success": 0, "action": "NotFound", "message": "no"})

    transport = httpx.MockTransport(handler)
    tags_doc = {
        "0": {
            "tags": [
                {"category": "x", "tags": [{"id": "17", "name": "口交"}]}
            ]
        }
    }
    with JavdbClient(transport=transport) as c:
        r = Resolver(c, tags_doc=tags_doc)
        movies = run_works(
            c,
            r,
            WorksQuery(actors=["A5yq"], tags=["口交"], single=True, zone="censored"),
        )
    assert len(movies) == 1
    assert movies[0]["id"] == "ZY5eq"


def test_run_works_unknown_tag_does_not_abort_actor_list():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/actors/A5yq"):
            return httpx.Response(
                200,
                json={"success": 1, "data": {"actor": {"id": "A5yq"}}},
            )
        if "/movies/tags" in path:
            assert "filter_by_tags" not in request.url.params or request.url.params.get(
                "filter_by_tags"
            ) in {"", None}
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "data": {
                        "movies": [
                            {"id": "m1", "number": "X-1", "title": "t"}
                        ]
                    },
                },
            )
        return httpx.Response(200, json={"success": 0})

    tags_doc = {
        "0": {"tags": [{"category": "x", "tags": [{"id": "17", "name": "口交"}]}]}
    }
    meta: dict = {}
    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        movies = run_works(
            c,
            Resolver(c, tags_doc=tags_doc),
            WorksQuery(actors=["A5yq"], tags=["根本没有这标签"], zone="censored"),
            meta_out=meta,
        )
    assert len(movies) == 1
    assert meta.get("unknown_tags") == ["根本没有这标签"]
