from typer.testing import CliRunner

from moviedb.cli import app


def test_help():
    r = CliRunner().invoke(app, ["--help"])
    assert r.exit_code == 0
    assert "recon-smoke" in r.stdout
    assert "search" in r.stdout
    assert "works" in r.stdout
