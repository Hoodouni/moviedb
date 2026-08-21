from moviedb.magnets import (
    filter_magnets,
    magnet_uri,
    magnets_from_data,
    pick_best_magnet,
)


def test_pick_best_prefers_cnsub_then_size():
    mags = [
        {"hash": "a", "cnsub": False, "hd": True, "size": 9000, "name": "big"},
        {"hash": "b", "cnsub": True, "hd": False, "size": 1000, "name": "sub"},
        {"hash": "c", "cnsub": True, "hd": True, "size": 2000, "name": "best"},
    ]
    best = pick_best_magnet(mags)
    assert best is not None
    assert best["hash"] == "c"


def test_filter_cnsub_min_size():
    mags = [
        {"hash": "a", "cnsub": True, "size": 500},
        {"hash": "b", "cnsub": True, "size": 5000},
        {"hash": "c", "cnsub": False, "size": 9000},
    ]
    out = filter_magnets(mags, cnsub=True, min_size=1000)
    assert [m["hash"] for m in out] == ["b"]


def test_magnet_uri():
    u = magnet_uri({"hash": "abc123", "name": "SSIS-001"})
    assert u.startswith("magnet:?xt=urn:btih:abc123")
    assert "dn=" in u


def test_magnets_from_data():
    assert len(magnets_from_data({"magnets": [{"hash": "x"}]})) == 1
