"""CLI --json uses shared envelope for foundation resources."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from typer.testing import CliRunner

from moviedb.cli import app
from moviedb.contract import ToolResult, fail_result, ok_result
from moviedb.db import cache_movie_detail, connect

runner = CliRunner()


def _parse(stdout: str) -> dict:
    return json.loads(stdout)


def test_tag_search_json_envelope(tmp_path: Path):
    db = tmp_path / "lib.db"
    conn = connect(db)
    cache_movie_detail(
        conn,
        {
            "id": "m1",
            "number": "A-1",
            "title": "t",
            "tags": [{"name": "制服"}],
        },
    )
    conn.close()
    with patch("moviedb.db.DEFAULT_DB_PATH", db):
        r = runner.invoke(app, ["tag", "search", "-t", "制服", "--json"])
    assert r.exit_code == 0, r.output
    body = _parse(r.stdout)
    assert body["ok"] is True
    assert body["action"] == "tag.search"
    assert "data" in body and "meta" in body
    assert body["error"] is None
    assert body["data"]["count"] >= 1


def test_tag_search_validation_exit_2():
    r = runner.invoke(app, ["tag", "search", "--json"])
    assert r.exit_code == 2
    body = _parse(r.stdout)
    assert body["ok"] is False
    assert body["error"]["code"] == "validation"


def test_queue_list_json_auth_envelope():
    with patch("moviedb.cli._client_with_optional_auth") as mock_c:
        client = MagicMock()
        client.token = None
        client.__enter__ = MagicMock(return_value=client)
        client.__exit__ = MagicMock(return_value=False)
        mock_c.return_value = client
        r = runner.invoke(app, ["queue", "list", "--json"])
    assert r.exit_code == 2
    body = _parse(r.stdout)
    assert body["ok"] is False
    assert body["action"] == "queue.list"
    assert body["error"]["code"] == "auth_required"


def test_works_json_envelope_mock():
    result = ok_result(
        "works.list",
        {
            "movies": [
                {
                    "id": "1",
                    "number": "X-1",
                    "title": "t",
                    "release_date": "2024-01-01",
                    "score": None,
                    "has_cnsub": None,
                    "magnets_count": None,
                    "ranking": None,
                }
            ],
            "count": 1,
            "filter": {"zone": "censored"},
        },
        meta={"source": "remote", "count": 1},
    )
    with patch("moviedb.cli._client_with_optional_auth") as mock_c:
        client = MagicMock()
        client.__enter__ = MagicMock(return_value=client)
        client.__exit__ = MagicMock(return_value=False)
        mock_c.return_value = client
        with patch("moviedb.services.works_list", return_value=result):
            # patch where imported inside works_cmd
            with patch("moviedb.cli.works_list", create=True):
                pass
        with patch("moviedb.services.works_list", return_value=result):
            # works_cmd does: from moviedb.services import works_list
            import moviedb.services as svc

            with patch.object(svc, "works_list", return_value=result):
                r = runner.invoke(app, ["works", "--json", "--limit", "1"])
    assert r.exit_code == 0, r.output
    body = _parse(r.stdout)
    assert body["ok"] is True
    assert body["action"] == "works.list"
    assert body["data"]["count"] == 1


def test_movie_get_json_envelope_mock():
    result = ok_result(
        "movie.get",
        {
            "movie": {
                "id": "mid",
                "number": "SSNI-520",
                "title": "t",
                "tags_canon": ["sm"],
            },
            "id": "mid",
            "number": "SSNI-520",
        },
        meta={"source": "remote"},
    )
    with patch("moviedb.cli._client_with_optional_auth") as mock_c:
        client = MagicMock()
        client.__enter__ = MagicMock(return_value=client)
        client.__exit__ = MagicMock(return_value=False)
        mock_c.return_value = client
        import moviedb.services as svc

        with patch.object(svc, "movie_get", return_value=result):
            r = runner.invoke(app, ["movie", "get", "SSNI-520", "--json"])
    assert r.exit_code == 0, r.output
    body = _parse(r.stdout)
    assert body["ok"] is True
    assert body["action"] == "movie.get"
    assert body["data"]["number"] == "SSNI-520"


def test_top_json_auth():
    with patch("moviedb.cli._client_with_optional_auth") as mock_c:
        client = MagicMock()
        client.token = None
        client.__enter__ = MagicMock(return_value=client)
        client.__exit__ = MagicMock(return_value=False)
        mock_c.return_value = client
        r = runner.invoke(app, ["top", "--json"])
    assert r.exit_code == 2
    body = _parse(r.stdout)
    assert body["ok"] is False
    assert body["action"] == "top.list"
    assert body["error"]["code"] == "auth_required"
