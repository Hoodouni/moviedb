from unittest.mock import MagicMock

from moviedb.agent_files import CATALOG_TOOLS, WRITE_TOOLS
from moviedb.agent_tools import ToolContext, catalog_schemas, run_tool
from moviedb.models import ApiEnvelope


def test_catalog_covers_closed_set():
    names = {t["name"] for t in catalog_schemas()}
    assert "search" in names
    assert "show_cards" in names
    assert "queue_add" in names
    assert names == set(CATALOG_TOOLS)
    write = {t["name"] for t in catalog_schemas() if t.get("write")}
    assert write == set(WRITE_TOOLS)


def test_show_cards_does_not_hit_client():
    client = MagicMock()
    ctx = ToolContext(client=client, home=None, agent_id="finder")
    result = run_tool(
        "show_cards",
        {
            "kind": "movies",
            "items": [
                {
                    "id": "x",
                    "number": "DASD-321",
                    "title": "铁牢",
                    "cover_url": "http://c/x.jpg",
                }
            ],
        },
        ctx,
    )
    assert result.ok
    assert ctx.cards
    assert ctx.cards[0]["kind"] == "movies"
    assert ctx.cards[0]["items"][0]["number"] == "DASD-321"
    client.assert_not_called()


def test_search_slims_movies():
    client = MagicMock()
    client.search.return_value = ApiEnvelope(
        success=1,
        data={
            "movies": [
                {
                    "id": "a1",
                    "number": "KAWD-701",
                    "title": "轮奸",
                    "secret": "drop-me",
                    "cover_url": "http://c/a.jpg",
                }
            ]
        },
    )
    ctx = ToolContext(client=client, home=None, agent_id="finder")
    result = run_tool("search", {"q": "鈴木心春", "type": "movie"}, ctx)
    assert result.ok
    movies = result.data["movies"]
    assert movies[0]["number"] == "KAWD-701"
    assert "secret" not in movies[0]
    client.search.assert_called_once()
