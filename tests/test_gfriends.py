from moviedb.gfriends import (
    build_name_index,
    find_avatars,
    pick_best_avatar,
    _norm_name,
)


def test_norm_name():
    assert _norm_name("葵 つかさ") == _norm_name("葵つかさ")
    assert _norm_name("AI-Fix-Test") != ""


def test_build_and_find():
    tree = {
        "Content": {
            "Graphis": {
                "葵つかさ.jpg": "葵つかさ.jpg?t=1",
                "AI-Fix-葵つかさ.jpg": "AI-Fix-葵つかさ.jpg?t=2",
            },
            "Minnano": {
                "大橋未久.jpg": "大橋未久.jpg?t=3",
            },
        }
    }
    idx = build_name_index(tree)
    hits = find_avatars(["葵つかさ", "葵司"], idx)
    assert hits
    best = pick_best_avatar(hits)
    assert best is not None
    assert str(best["filename"]).startswith("AI-Fix-")
    hits2 = find_avatars(["大橋未久"], idx)
    assert hits2[0]["bucket"] == "Minnano"
