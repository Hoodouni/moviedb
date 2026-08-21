import httpx

from moviedb.client import JavdbClient


def test_rankings_movies_params():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/rankings")
        assert request.url.params["type"] == "censored"
        assert request.url.params["period"] == "weekly"
        return httpx.Response(
            200,
            json={
                "success": 1,
                "data": {
                    "movies": [
                        {"id": "a", "number": "SSIS-001", "title": "t"}
                    ]
                },
            },
        )

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        env = c.rankings(type_="censored", period="weekly")
        assert env.ok
        assert env.data["movies"][0]["id"] == "a"


def test_ranking_actors_aliases_period():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/rankings/actors")
        assert request.url.params["type"] == "daily"
        return httpx.Response(200, json={"success": 1, "data": {"actors": []}})

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        assert c.ranking_actors("day").ok


def test_ranking_playback_params():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/rankings/playback")
        assert request.url.params["filter_by"] == "all"
        assert request.url.params["period"] == "daily"
        return httpx.Response(200, json={"success": 1, "data": {"movies": []}})

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        assert c.ranking_playback().ok


def test_review_movies_want_watch():
    def handler(request: httpx.Request) -> httpx.Response:
        assert "/review_movies" in request.url.path
        assert request.url.params["status"] == "want_watch"
        assert request.url.params["page"] == "1"
        return httpx.Response(
            200,
            json={"success": 1, "data": {"movies": [{"id": "ZY5eq"}]}},
        )

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        env = c.review_movies("want_watch")
        assert env.data["movies"][0]["id"] == "ZY5eq"


def test_recent_viewed():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/recent_viewed")
        return httpx.Response(200, json={"success": 1, "data": {"movies": []}})

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        assert c.recent_viewed().ok
