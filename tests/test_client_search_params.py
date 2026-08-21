import httpx

from moviedb.client import JavdbClient


def test_search_passes_type_and_zone():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["q"] == "SSIS"
        assert request.url.params["type"] == "movie"
        assert request.url.params["movie_type"] == "0"
        assert request.url.params["page"] == "1"
        return httpx.Response(200, json={"success": 1, "data": {"movies": []}})

    transport = httpx.MockTransport(handler)
    with JavdbClient(transport=transport) as c:
        env = c.search("SSIS", type_="movie", zone="censored")
        assert env.ok


def test_movies_tags_filter():
    def handler(request: httpx.Request) -> httpx.Response:
        assert "/movies/tags" in str(request.url)
        assert request.url.params["filter_by"] == "0:a:A5yq:s::"
        assert request.url.params["filter_by_tags"] == "17"
        return httpx.Response(200, json={"success": 1, "data": {"movies": []}})

    transport = httpx.MockTransport(handler)
    with JavdbClient(transport=transport) as c:
        env = c.movies_tags(filter_by="0:a:A5yq:s::", filter_by_tags="17")
        assert env.ok


def test_collected_lists_sends_sort_by():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/users/collected_lists")
        assert request.url.params["sort_by"] == "created"
        assert request.url.params["page"] == "1"
        return httpx.Response(
            200, json={"success": 1, "data": {"lists": [], "current_page": 1}}
        )

    with JavdbClient(transport=httpx.MockTransport(handler)) as c:
        env = c.collected_lists(page=1)
        assert env.ok


def test_actor_collect_form():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert "collect_actions" in str(request.url)
        body = request.content.decode()
        assert "name=collect" in body
        return httpx.Response(200, json={"success": 1, "data": {}})

    transport = httpx.MockTransport(handler)
    with JavdbClient(transport=transport) as c:
        env = c.actor_collect_action("A5yq", "collect")
        assert env.ok
