import pytest

from moviedb.resolve import (
    AmbiguousError,
    ResolveNotFound,
    pick_entity_id,
    pick_movie_id,
    resolve_tag_ids,
)


def test_pick_movie_exact_number():
    movies = [
        {"id": "a", "number": "SSIS-001"},
        {"id": "b", "number": "SSIS-002"},
    ]
    assert pick_movie_id(movies, "ssis-001") == "a"


def test_pick_entity_exact_name():
    items = [{"id": "A5yq", "name": "楓花戀"}, {"id": "x", "name": "其他"}]
    assert pick_entity_id(items, "楓花戀") == "A5yq"


def test_pick_entity_by_id():
    items = [{"id": "A5yq", "name": "楓花戀"}]
    assert pick_entity_id(items, "A5yq") == "A5yq"


def test_pick_entity_other_name():
    items = [
        {
            "id": "kzx6",
            "name": "田中檸檬",
            "other_name": "楓カレン,楓花戀,枫花恋",
        }
    ]
    assert pick_entity_id(items, "枫花恋") == "kzx6"


def test_pick_entity_zone_disambiguates_same_name():
    items = [
        {"id": "0JEb", "name": "大橋未久", "type": 0},
        {"id": "21Jp", "name": "大橋未久", "type": 1},
    ]
    assert pick_entity_id(items, "大橋未久", zone="censored") == "0JEb"
    assert pick_entity_id(items, "大橋未久", zone="uncensored") == "21Jp"
    assert pick_entity_id(items, "大桥未久", zone="uncensored") == "21Jp"


def test_pick_entity_ambiguous():
    items = [
        {"id": "1", "name": "同名"},
        {"id": "2", "name": "同名"},
    ]
    with pytest.raises(AmbiguousError) as ei:
        pick_entity_id(items, "同名")
    assert len(ei.value.candidates) == 2


def test_resolve_tag_by_name():
    doc = {
        "0": {
            "tags": [
                {
                    "category": "行為",
                    "tags": [
                        {"id": "17", "name": "口交"},
                        {"id": "18", "name": "單體作品"},
                    ],
                }
            ]
        }
    }
    assert resolve_tag_ids(["口交"], "censored", doc) == ["17"]


def test_resolve_tag_simplified_matches_traditional():
    doc = {
        "0": {
            "tags": [
                {
                    "category": "角色",
                    "tags": [{"id": "48", "name": "蕩婦"}],
                }
            ]
        }
    }
    assert resolve_tag_ids(["荡妇"], "censored", doc) == ["48"]
    assert resolve_tag_ids(["蕩婦"], "censored", doc) == ["48"]


def test_resolve_tag_id_preferred():
    doc = {
        "0": {
            "tags": [
                {"category": "角色", "tags": [{"id": "48", "name": "蕩婦"}]}
            ]
        }
    }
    assert resolve_tag_ids(["48"], "censored", doc) == ["48"]


def test_resolve_tag_unknown_strict_raises():
    doc = {"0": {"tags": [{"category": "x", "tags": [{"id": "17", "name": "口交"}]}]}}
    try:
        resolve_tag_ids(["根本没有这标签"], "censored", doc)
        raise AssertionError("expected ResolveNotFound")
    except ResolveNotFound as e:
        assert "unknown tags" in str(e)


def test_resolve_tag_unknown_soft_skips():
    doc = {"0": {"tags": [{"category": "x", "tags": [{"id": "17", "name": "口交"}]}]}}
    missing: list[str] = []
    ids = resolve_tag_ids(
        ["口交", "根本没有这标签"],
        "censored",
        doc,
        strict=False,
        missing_out=missing,
    )
    assert ids == ["17"]
    assert missing == ["根本没有这标签"]
