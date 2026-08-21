from moviedb.play_sources import (
    is_uncensored_number,
    play_source_candidates,
    number_slug,
)


def test_number_slug_normalizes():
    assert number_slug("SSIS-001") == "ssis-001"
    assert number_slug("FC2_PPV_1234567") == "fc2-ppv-1234567"


def test_uncensored_numbers():
    assert is_uncensored_number("FC2-PPV-4323761")
    assert is_uncensored_number("HEYZO-1234")
    assert is_uncensored_number("1PONDO-010121_001")
    assert is_uncensored_number("CARIB-010121-001")
    assert not is_uncensored_number("SSIS-001")
    assert not is_uncensored_number("START-626")


def test_uncensored_jable_and_njav_before_missav():
    srcs = play_source_candidates("FC2-PPV-4323761")
    names = [s["name"] for s in srcs]
    assert "Jable" in names
    assert "NJAV" in names
    assert names.index("Jable") < names.index("MissAV")
    jable = next(s for s in srcs if s["name"] == "Jable")
    assert "/videos/fc2-ppv-4323761/" in jable["url"]


def test_censored_missav_first_still_has_mirrors():
    srcs = play_source_candidates("SSIS-001")
    assert srcs[0]["name"] == "MissAV"
    names = {s["name"] for s in srcs}
    assert {"Jable", "NJAV", "SupJAV"}.issubset(names)
