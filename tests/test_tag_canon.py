"""Canonical tag normalize / match."""

from moviedb.tag_canon import (
    NOISE_TAGS,
    canonize_names,
    expand_query_token,
    is_noise,
    match_canons,
    normalize_label,
    to_canon,
    unmapped_labels,
)


def test_normalize_strips_and_casefold_ascii():
    assert normalize_label("  JK ") == "jk"
    assert normalize_label("制服") == "制服"


def test_noise_tags_dropped():
    assert is_noise("人氣標題")
    assert is_noise("店長推薦")
    assert is_noise("知名女優")
    assert not is_noise("制服")
    assert "人氣標題" in NOISE_TAGS or is_noise("人气标题")


def test_canonize_maps_synonyms_to_same_canon():
    a = canonize_names(["背後插入"])
    b = canonize_names(["後入"])
    c = canonize_names(["后入"])
    assert a == b == c
    assert a  # non-empty


def test_canonize_uniform_cluster():
    assert canonize_names(["校服"]) & canonize_names(["制服"])
    assert canonize_names(["高中女生"]) & canonize_names(["jk"])


def test_canonize_gag():
    assert canonize_names(["口枷"]) == canonize_names(["口球"])


def test_canonize_drops_noise_keeps_content():
    out = canonize_names(["制服", "店長推薦", "人氣標題", "中出"])
    assert "制服" in out
    assert "中出" in out
    assert not any("店" in x or "人气" in x or "人氣" in x or "推荐" in x or "推薦" in x for x in out)


def test_expand_query_token():
    exp = expand_query_token("後入")
    assert "背後插入" in exp or "後入" in exp


def test_match_canons_all_and_any():
    movie = canonize_names(["制服", "背後插入", "中出"])
    assert match_canons(movie, ["制服", "後入"], mode="all")
    assert not match_canons(movie, ["制服", "口球"], mode="all")
    assert match_canons(movie, ["口球", "制服"], mode="any")


def test_en_javdatabase_genres_map_to_canon():
    """Common javdatabase EN genres → known canons (known_only)."""
    cases = {
        "Kiss": "接吻",
        "Kissing": "接吻",
        "Solowork": "单体",
        "Solo Work": "单体",
        "Married Woman": "人妻",
        "Wife": "人妻",
        "Older Sister": "姐姐",
        "Pantyhose": "丝袜",
        "Stockings": "丝袜",
        "Cumshot": "颜射",
        "Lotion": "乳液",
        "Cosplay": "角色扮演",
        "Lesbian": "女同",
        "Anal": "肛交",
        "Handjob": "手淫",
        "Titty Fuck": "乳交",
        "Paizuri": "乳交",
        "Cowgirl": "女上位",
        "Missionary": "正常位",
        "Cunnilingus": "舔阴",
        "Finger Fuck": "手指插入",
        "Amateur": "素人",
        "Idol": "偶像",
        "Documentary": "纪录片",
        "Drama": "戏剧",
        "Hot Spring": "温泉",
        "Kimono": "和服",
        "Yukata": "和服",
        "Swimsuit": "泳装",
        "Bikini": "泳装",
        "Nurse": "护士",
        "Office Lady": "ol",
        "OL": "ol",
        "Shaved": "白虎",
        "Beautiful Girl": "美少女",
        "Creampie": "中出",
        "Facial": "颜射",
    }
    for raw, expected in cases.items():
        assert to_canon(raw, known_only=True) == expected, f"{raw!r} → {expected!r}"


def test_format_noise_not_canon():
    for raw in ("Hi-Def", "VR", "4K", "Featured Actress", "HD"):
        assert is_noise(raw)
        assert to_canon(raw, known_only=True) is None


def test_vague_en_not_mapped():
    """Bare vague EN words must not invent clusters."""
    for raw in ("Sexy", "Beautiful", "Hot", "Cum"):
        assert to_canon(raw, known_only=True) is None


def test_unmapped_labels_filters_noise_and_known():
    labels = ["Pantyhose", "Hi-Def", "Nymphomaniac", "Creampie", "Sexy"]
    out = unmapped_labels(labels)
    assert "Nymphomaniac" in out
    assert "Sexy" in out
    assert "Pantyhose" not in out
    assert "Creampie" not in out
    assert "Hi-Def" not in out
