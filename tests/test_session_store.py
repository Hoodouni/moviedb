import time

from moviedb.session import AuthState, load_auth, save_auth


def test_save_load_roundtrip(tmp_path):
    p = tmp_path / "auth.json"
    st = AuthState(token="abc", username="u", saved_at=int(time.time()))
    save_auth(st, p)
    assert oct(p.stat().st_mode & 0o777) == oct(0o600)
    got = load_auth(p)
    assert got is not None
    assert got.token == "abc"
    assert got.username == "u"


def test_load_missing(tmp_path):
    assert load_auth(tmp_path / "nope.json") is None
