import re

from moviedb.signature import make_jdsignature, jdsignature_parts

JD_RE = re.compile(r"^\d+\.[A-Za-z0-9]+\.[0-9a-f]{32}$")


def test_format_with_fixed_ts():
    sig = make_jdsignature(ts=1700000000)
    assert JD_RE.match(sig)
    ts, part2, dig = jdsignature_parts(sig)
    assert ts == "1700000000"
    assert part2 == "lpw6vgqzsp"
    assert len(dig) == 32


def test_same_ts_is_deterministic():
    assert make_jdsignature(ts=1700000000) == make_jdsignature(ts=1700000000)


def test_known_vector():
    # Golden from javdb-cli TestSignGolden / Python cross-check 2026-08-08
    assert (
        make_jdsignature(ts=1784134914)
        == "1784134914.lpw6vgqzsp.85b53cc0034eff62f361723615a3b8e3"
    )
