import pytest

from moviedb.filters import (
    build_entity_filter,
    build_tag_filter,
    normalize_main,
    parse_zone,
)


def test_build_tag_filter_empty():
    assert build_tag_filter("censored", None, None) == "0:t:::::"


def test_build_tag_filter_tags_year():
    assert (
        build_tag_filter("censored", None, ["17", "18"], "2023", "")
        == "0:t::17,18:2023::"
    )


def test_build_tag_filter_main_month():
    assert (
        build_tag_filter("censored", ["m", "c"], ["17"], "2023", "1")
        == "0:t:m,c:17:2023:1:"
    )


def test_build_entity_filter_actor():
    assert build_entity_filter("actor", "9Dqpw", "censored") == "0:a:9Dqpw"


def test_build_entity_filter_actor_main():
    assert (
        build_entity_filter("actor", "9Dqpw", "censored", ["m"]) == "0:a:9Dqpw:m::"
    )


def test_build_entity_filter_list():
    assert build_entity_filter("list", "RZ8Bm", "censored") == "0:l:RZ8Bm"


def test_normalize_main_flags():
    assert normalize_main(["s"]) == ["s"]
    assert normalize_main("mcs") == ["m", "c", "s"]


def test_parse_zone():
    assert parse_zone("censored") == 0
    assert parse_zone("0") == 0
    with pytest.raises(ValueError):
        parse_zone("all")
