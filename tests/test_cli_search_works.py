from typer.testing import CliRunner

from moviedb.cli import app

runner = CliRunner()


def test_help_lists_new_commands():
    r = runner.invoke(app, ["--help"])
    assert r.exit_code == 0
    out = r.stdout
    assert "search" in out
    assert "works" in out
    assert "favorites" in out


def test_works_help():
    r = runner.invoke(app, ["works", "--help"])
    assert r.exit_code == 0
    assert "--actor" in r.stdout
    assert "--tag" in r.stdout


def test_movie_images_help():
    r = runner.invoke(app, ["movie", "images", "--help"])
    assert r.exit_code == 0
    assert "--output" in r.stdout


def test_search_help():
    r = runner.invoke(app, ["search", "--help"])
    assert r.exit_code == 0
