from typer.testing import CliRunner

from moviedb.cli import app

runner = CliRunner()


def test_rank_help():
    r = runner.invoke(app, ["rank", "--help"])
    assert r.exit_code == 0
    assert "movies" in r.stdout
    assert "actors" in r.stdout
    assert "playback" in r.stdout


def test_queue_help():
    r = runner.invoke(app, ["queue", "--help"])
    assert r.exit_code == 0
    assert "list" in r.stdout
    assert "random" in r.stdout


def test_history_help():
    r = runner.invoke(app, ["history", "--help"])
    assert r.exit_code == 0
