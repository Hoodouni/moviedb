"""Multi-source enrich: quality filters, merge, javdatabase parse."""

from __future__ import annotations

from pathlib import Path

import httpx

from moviedb.db import cache_movie_detail, connect, search_by_canons
from moviedb.enrich import (
    EN_GENRE_NOISE,
    EnrichResult,
    filter_genres,
    map_genres_to_canons,
    merge_enrich_into_movie,
    parse_javdatabase_html,
)
from moviedb.enrich_javdatabase import JavdatabaseProvider
from moviedb.tag_canon import to_canon


def test_english_genre_maps_to_canon():
    assert to_canon("BDSM") == "sm" or to_canon("BDSM") == to_canon("SM")
    assert to_canon("Schoolgirl") == "jk" or to_canon("Schoolgirl") == to_canon("jk")
    assert to_canon("School Uniform") in {to_canon("制服"), "制服"}
    assert to_canon("Ropes & Ties") in {to_canon("拘束"), "拘束"}
    assert to_canon("Deep Throat") in {to_canon("深喉"), "深喉"}
    assert to_canon("Blowjob") in {to_canon("口交"), "口交"}
    assert to_canon("Big Tits") in {to_canon("巨乳"), "巨乳"}
    assert to_canon("Maid") in {to_canon("女仆"), "女仆", to_canon("女佣")}


def test_filter_genres_drops_format_noise():
    raw = [
        "BDSM",
        "Hi-Def",
        "VR",
        "Featured Actress",
        "Exclusive Distribution",
        "4K",
        "Maid",
        "Deep Throat",
        "Nymphomaniac",  # unmapped junk
    ]
    cleaned = filter_genres(raw)
    assert "BDSM" in cleaned
    assert "Maid" in cleaned
    assert "Deep Throat" in cleaned
    assert "Nymphomaniac" not in cleaned
    for n in EN_GENRE_NOISE:
        assert n not in {x.lower() for x in cleaned} and n not in cleaned


def test_map_genres_to_canons_quality():
    canons = map_genres_to_canons(
        ["BDSM", "Hi-Def", "Ropes & Ties", "Schoolgirl", "Featured Actress", "Nymphomaniac"]
    )
    assert "sm" in canons or to_canon("SM") in canons
    assert to_canon("拘束") in canons or "拘束" in canons
    assert "jk" in canons or to_canon("jk") in canons
    assert "hi-def" not in canons
    assert "featured actress" not in canons
    assert "nymphomaniac" not in canons


def test_boilerplate_plot_rejected():
    from moviedb.enrich import is_quality_plot

    assert not is_quality_plot(
        "JAV Database is the largest database of Japanese Adult Video Movies & Actresses. JAV Database allows"
    )
    assert is_quality_plot(
        "A schoolgirl in knee-high socks seduces her teacher after class in a small room."
    )


def test_parse_javdatabase_html_extracts_genres_and_plot():
    html = """
    <html><head><title>SONE-855 - X - JAV Database</title></head>
    <body>
    <a href="https://www.javdatabase.com/genres/bdsm/">BDSM</a>
    <a href="https://www.javdatabase.com/genres/hi-def/">Hi-Def</a>
    <a href="https://www.javdatabase.com/genres/maid/">Maid</a>
    <a href="https://www.javdatabase.com/genres/deep-throat/">Deep Throat</a>
    <div class="entry-content">
      <h2>About</h2>
      <p>A long enough plot paragraph about the maid story for testing purposes only.</p>
    </div>
    </body></html>
    """
    parsed = parse_javdatabase_html(html, number="SONE-855")
    assert "BDSM" in parsed["genres"]
    assert "Maid" in parsed["genres"]
    assert "Hi-Def" in parsed["genres"]  # raw parse keeps; filter later
    assert parsed.get("plot")
    assert "maid" in (parsed.get("plot") or "").lower()


def test_parse_javdatabase_html_title_maker_series():
    html = """
    <html>
    <head>
      <title>SSNI-520 - Absolute Domain of a Schoolgirl - JAV Database</title>
      <meta property="og:title" content="SSNI-520 - Absolute Domain of a Schoolgirl" />
    </head>
    <body>
    <a href="https://www.javdatabase.com/makers/s1-no1-style/">S1 NO.1 STYLE</a>
    <a href="https://www.javdatabase.com/series/absolute-domain/">Absolute Domain</a>
    <a href="https://www.javdatabase.com/genres/schoolgirl/">Schoolgirl</a>
    <a href="https://www.javdatabase.com/genres/nymphomaniac/">Nymphomaniac</a>
    <div class="entry-content">
      <h2>About</h2>
      <p>A schoolgirl in knee-high socks seduces her teacher after class in a small room.</p>
    </div>
    </body></html>
    """
    parsed = parse_javdatabase_html(html, number="SSNI-520")
    assert parsed.get("title_en") == "Absolute Domain of a Schoolgirl"
    assert parsed.get("maker") == "S1 NO.1 STYLE"
    assert parsed.get("series") == "Absolute Domain"
    assert "Schoolgirl" in parsed["genres"]
    assert "Nymphomaniac" in parsed["genres"]


def test_parse_javdatabase_html_skips_actor_only_title():
    html = """
    <html><head><title>SSNI-520 - Arina Arata - JAV Database</title></head>
    <body>
    <a href="/genres/schoolgirl/">Schoolgirl</a>
    <p>A schoolgirl in knee-high socks seduces her teacher after class in a small room.</p>
    </body></html>
    """
    parsed = parse_javdatabase_html(html, number="SSNI-520")
    assert parsed.get("title_en") is None


def test_merge_enrich_unions_canons_and_keeps_javdb():
    movie = {
        "id": "x1",
        "number": "SONE-855",
        "title": "t",
        "tags": [
            {"name": "SM"},
            {"name": "单体作品"},
            {"name": "女佣"},
        ],
    }
    enrich = EnrichResult(
        source="javdatabase",
        number="SONE-855",
        genres=["BDSM", "Ropes & Ties", "Hi-Def", "Deep Throat"],
        plot="A willing maid follows every explicit order in a long enough story synopsis for tests.",
        title_en="English title",
    )
    merged = merge_enrich_into_movie(movie, enrich)
    canons = set(merged["tags_canon"])
    assert "sm" in canons or to_canon("SM") in canons
    assert "单体" in canons or to_canon("单体作品") in canons
    assert to_canon("深喉") in canons or "深喉" in canons
    assert merged.get("plot")
    assert "hi-def" not in canons
    assert merged["id"] == "x1"
    assert merged["number"] == "SONE-855"


def test_merge_fills_empty_fields_and_unmapped():
    movie = {
        "id": "javdb-99",
        "number": "SSNI-520",
        "title": "javdb title",
        "summary": "已有中文简介不应被覆盖",
        "tags": [{"name": "SM"}],
    }
    enrich = EnrichResult(
        source="javdatabase",
        number="SSNI-520",
        genres=["BDSM", "Hi-Def", "Nymphomaniac", "Deep Throat"],
        plot="A schoolgirl in knee-high socks seduces her teacher after class in a small room.",
        title_en="Absolute Domain",
        maker="S1 NO.1 STYLE",
        series="Absolute Domain Series",
    )
    assert "Nymphomaniac" in enrich.unmapped_genres
    assert "Hi-Def" not in enrich.unmapped_genres
    assert "BDSM" not in enrich.unmapped_genres

    merged = merge_enrich_into_movie(movie, enrich)
    assert merged["id"] == "javdb-99"
    assert merged["number"] == "SSNI-520"
    assert merged["title_en"] == "Absolute Domain"
    assert merged["maker"] == "S1 NO.1 STYLE"
    assert merged["series"] == "Absolute Domain Series"
    assert merged["plot"]
    assert merged["summary"] == "已有中文简介不应被覆盖"
    assert "Nymphomaniac" in merged["unmapped_genres"]
    assert "Hi-Def" not in merged["unmapped_genres"]


def test_merge_does_not_overwrite_existing_maker_title_en():
    movie = {
        "id": "x",
        "number": "SSNI-520",
        "title_en": "Keep Me",
        "maker": "Keep Maker",
        "series": "Keep Series",
        "tags": [],
    }
    enrich = EnrichResult(
        source="javdatabase",
        number="SSNI-520",
        genres=["Maid"],
        title_en="Overwrite?",
        maker="New Maker",
        series="New Series",
        plot="A willing maid follows every explicit order in a long enough story synopsis for tests.",
    )
    merged = merge_enrich_into_movie(movie, enrich)
    assert merged["title_en"] == "Keep Me"
    assert merged["maker"] == "Keep Maker"
    assert merged["series"] == "Keep Series"


def test_javdatabase_provider_http_mock():
    html = """
    <html><head><title>SSNI-520 - Absolute Domain of a Schoolgirl - JAV Database</title></head><body>
    <a href="/makers/s1/">S1 NO.1 STYLE</a>
    <a href="/series/absolute-domain/">Absolute Domain</a>
    <a href="/genres/schoolgirl/">Schoolgirl</a>
    <a href="/genres/school-uniform/">School Uniform</a>
    <a href="/genres/hi-def/">Hi-Def</a>
    <a href="/genres/nymphomaniac/">Nymphomaniac</a>
    <a href="/genres/knee-high-socks/">Knee-High Socks</a>
    <div class="entry-content"><p>About the schoolgirl absolute domain story with enough length.</p></div>
    </body></html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        assert "ssni-520" in str(request.url).lower()
        return httpx.Response(200, text=html)

    transport = httpx.MockTransport(handler)
    p = JavdatabaseProvider(transport=transport)
    result = p.fetch("SSNI-520")
    assert result is not None
    assert result.ok
    assert "Schoolgirl" in result.genres
    assert "Hi-Def" not in filter_genres(result.genres) or "Hi-Def" in result.genres
    # provider should expose filtered content genres
    assert result.genres_clean
    assert "Schoolgirl" in result.genres_clean
    assert "Hi-Def" not in result.genres_clean
    assert "Nymphomaniac" in result.unmapped_genres
    assert result.maker == "S1 NO.1 STYLE"
    assert result.series == "Absolute Domain"
    assert result.title_en == "Absolute Domain of a Schoolgirl"
    canons = map_genres_to_canons(result.genres_clean)
    assert "jk" in canons or to_canon("jk") in canons
    assert to_canon("制服") in canons or "制服" in canons


def test_javdatabase_provider_normalizes_slug():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        html = """
        <html><head><title>SSNI-520</title></head><body>
        <a href="/genres/maid/">Maid</a>
        <p>A willing maid follows every explicit order in a long enough story synopsis for tests.</p>
        </body></html>
        """
        return httpx.Response(200, text=html)

    transport = httpx.MockTransport(handler)
    p = JavdatabaseProvider(transport=transport, cache_dir=None)
    result = p.fetch("SSNI520")
    assert result is not None
    assert result.ok
    assert seen, "expected HTTP request"
    assert "/movies/ssni-520/" in seen[0].lower()


def test_cache_after_enrich_searchable(tmp_path: Path):
    conn = connect(tmp_path / "lib.db")
    movie = {
        "id": "m1",
        "number": "SONE-855",
        "title": "maid",
        "tags": [{"name": "SM"}, {"name": "单体作品"}],
    }
    enrich = EnrichResult(
        source="javdatabase",
        number="SONE-855",
        genres=["BDSM", "Deep Throat", "Hi-Def"],
        plot="A willing maid follows every order in this explicit story with enough length.",
    )
    merged = merge_enrich_into_movie(movie, enrich)
    cache_movie_detail(conn, merged)
    hits = search_by_canons(conn, ["sm"], mode="all")
    assert any(h["id"] == "m1" for h in hits)
    hits2 = search_by_canons(conn, ["深喉"], mode="all")
    assert any(h["id"] == "m1" for h in hits2)
    assert "nymphomaniac" not in set(merged.get("tags_canon") or [])
