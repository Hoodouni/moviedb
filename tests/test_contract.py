"""Machine envelope contract."""

from moviedb.contract import (
    CODE_AMBIGUOUS,
    CODE_AUTH_EXPIRED,
    CODE_AUTH_REQUIRED,
    CODE_INTERNAL,
    CODE_NOT_FOUND,
    CODE_RATE_LIMITED,
    CODE_REMOTE,
    CODE_VALIDATION,
    EXIT_ERROR,
    EXIT_OK,
    EXIT_USAGE,
    fail_result,
    from_exception,
    http_status,
    ok_result,
    slim_movie,
)
from moviedb.errors import AuthRequired, NotFound
from moviedb.resolve import AmbiguousError


def test_ok_envelope_shape():
    r = ok_result("works.list", {"movies": [], "count": 0}, meta={"page": 1})
    d = r.to_dict()
    assert d["ok"] is True
    assert d["action"] == "works.list"
    assert d["data"]["count"] == 0
    assert d["error"] is None
    assert d["meta"]["page"] == 1
    assert r.exit_code() == EXIT_OK


def test_fail_usage_exit_codes():
    assert fail_result("x", CODE_AMBIGUOUS, "a").exit_code() == EXIT_USAGE
    assert fail_result("x", CODE_VALIDATION, "a").exit_code() == EXIT_USAGE
    assert fail_result("x", CODE_AUTH_REQUIRED, "a").exit_code() == EXIT_USAGE
    assert fail_result("x", CODE_NOT_FOUND, "a").exit_code() == EXIT_ERROR


def test_from_exception_ambiguous_candidates():
    e = AmbiguousError("many", [{"id": "1", "number": "A-1"}])
    r = from_exception("movie.get", e)
    assert r.ok is False
    assert r.error["code"] == CODE_AMBIGUOUS
    assert r.error["candidates"][0]["id"] == "1"
    assert r.exit_code() == EXIT_USAGE


def test_from_exception_auth_not_found():
    assert from_exception("q", AuthRequired("login")).error["code"] == CODE_AUTH_REQUIRED
    assert from_exception("q", NotFound("x")).error["code"] == CODE_NOT_FOUND


def test_slim_movie_stable_keys():
    s = slim_movie(
        {
            "id": "x",
            "number": "SSNI-520",
            "title": "t",
            "release_date": "2019-01-02T00:00",
            "canons": ["制服"],
        }
    )
    assert s["id"] == "x"
    assert s["number"] == "SSNI-520"
    assert s["release_date"] == "2019-01-02"
    assert s["tags_canon"] == ["制服"]


def test_slim_movie_keeps_stills():
    s = slim_movie(
        {
            "id": "x",
            "number": "A-1",
            "title": "t",
            "cover_url": "https://c/cover.jpg",
            "thumb_url": "https://c/thumb.jpg",
        }
    )
    assert s["cover_url"] == "https://c/cover.jpg"
    assert s["thumb_url"] == "https://c/thumb.jpg"


def test_http_status_mapping():
    assert http_status(ok_result("x", {})) == 200
    assert http_status(fail_result("x", CODE_VALIDATION, "a")) == 400
    assert http_status(fail_result("x", CODE_NOT_FOUND, "a")) == 404
    assert http_status(fail_result("x", CODE_AUTH_REQUIRED, "a")) == 403
    assert http_status(fail_result("x", CODE_AUTH_EXPIRED, "a")) == 403
    assert http_status(fail_result("x", CODE_AMBIGUOUS, "a")) == 409
    assert http_status(fail_result("x", CODE_RATE_LIMITED, "a")) == 429
    assert http_status(fail_result("x", CODE_REMOTE, "a")) == 502
    assert http_status(fail_result("x", CODE_INTERNAL, "a")) == 500
