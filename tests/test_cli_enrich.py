"""CLI movie enrich: help flags + dry-run batch + single-ref mock."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
from typer.testing import CliRunner

from moviedb.cli import app
from moviedb.db import connect, scan_path
from moviedb.enrich_javdatabase import JavdatabaseProvider
from moviedb.models import ApiEnvelope

runner = CliRunner()


def test_movie_enrich_help_has_batch_flags():
    r = runner.invoke(app, ["movie", "enrich", "--help"])
    assert r.exit_code == 0
    out = r.stdout
    assert "--from" in out
    assert "--limit" in out
    assert "--dry-run" in out
    assert "--year" in out
    assert "--refresh" in out


def test_movie_enrich_requires_refs_or_from():
    r = runner.invoke(app, ["movie", "enrich"])
    assert r.exit_code == 2
    combined = (r.stderr or "") + (r.stdout or "") + (r.output or "")
    assert "need refs" in combined.lower()


def test_movie_enrich_dry_run_owned(tmp_path: Path):
    media = tmp_path / "media"
    media.mkdir()
    (media / "SSNI-520.mp4").write_bytes(b"x")
    (media / "SONE-855.mp4").write_bytes(b"y")
    db_path = tmp_path / "lib.db"
    conn = connect(db_path)
    scan_path(conn, media)
    conn.close()

    with patch("moviedb.db.DEFAULT_DB_PATH", db_path):
        with patch("moviedb.cli._client_with_optional_auth") as mock_c:
            client = MagicMock()
            client.__enter__ = MagicMock(return_value=client)
            client.__exit__ = MagicMock(return_value=False)
            mock_c.return_value = client
            r = runner.invoke(
                app,
                [
                    "movie",
                    "enrich",
                    "--from",
                    "owned",
                    "--dry-run",
                    "--limit",
                    "10",
                    "--json",
                ],
            )
    assert r.exit_code == 0, r.output
    assert "SSNI-520" in r.stdout
    assert "SONE-855" in r.stdout
    assert "dry_run" in r.stdout


def test_movie_enrich_single_ref_mock(tmp_path: Path):
    db_path = tmp_path / "lib.db"
    connect(db_path).close()

    movie = {
        "id": "mid1",
        "number": "SSNI-520",
        "title": "t",
        "tags": [{"name": "SM"}],
    }
    html = """
    <html><head><title>SSNI-520 - Absolute Domain of a Schoolgirl - JAV Database</title></head>
    <body>
    <a href="/genres/schoolgirl/">Schoolgirl</a>
    <a href="/genres/nymphomaniac/">Nymphomaniac</a>
    <a href="/genres/hi-def/">Hi-Def</a>
    <div class="entry-content">
      <h2>About</h2>
      <p>A schoolgirl in knee-high socks seduces her teacher after class in a small room.</p>
    </div>
    </body></html>
    """
    transport = httpx.MockTransport(lambda _req: httpx.Response(200, text=html))

    class _FakeResolver:
        def __init__(self, client):
            pass

        def movie(self, ref: str) -> str:
            return "mid1"

    class _ProvCM:
        def __init__(self, *a, **k):
            self._p = JavdatabaseProvider(transport=transport, cache_dir=None)

        def __enter__(self):
            return self._p

        def __exit__(self, *a):
            self._p.close()

    with patch("moviedb.db.DEFAULT_DB_PATH", db_path):
        with patch("moviedb.cli._client_with_optional_auth") as mock_c:
            client = MagicMock()
            client.__enter__ = MagicMock(return_value=client)
            client.__exit__ = MagicMock(return_value=False)
            client.movie.return_value = ApiEnvelope(success=1, data={"movie": movie})
            mock_c.return_value = client
            with patch("moviedb.cli.Resolver", _FakeResolver):
                with patch(
                    "moviedb.enrich_javdatabase.JavdatabaseProvider",
                    _ProvCM,
                ):
                    r = runner.invoke(
                        app,
                        ["movie", "enrich", "SSNI-520", "--json", "--no-cache"],
                    )
    assert r.exit_code == 0, r.output
    assert "SSNI-520" in r.stdout
    assert "unmapped_genres" in r.stdout
    assert "Nymphomaniac" in r.stdout
    assert "provider_ok" in r.stdout
