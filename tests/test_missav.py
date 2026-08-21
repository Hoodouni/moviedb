from moviedb.missav import missav_candidates, number_slug


def test_number_slug():
    assert number_slug("SSIS-001") == "ssis-001"
    assert number_slug("FC2-PPV-1234567") == "fc2-ppv-1234567"


def test_candidates_include_dm16_and_search():
    c = missav_candidates("SSIS-001")
    assert "https://missav.ws/dm16/ssis-001" in c
    assert any(x.endswith("/search/ssis-001") for x in c)
