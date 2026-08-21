"""Multi-source metadata enrich: merge policy + quality filters.

JavDB remains source of truth for id/number/magnets.
External providers only contribute plot / genres / structural fields
after noise filtering and tag_canon mapping.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Iterable

from moviedb.tag_canon import (
    canonize_movie_tags,
    is_noise,
    normalize_label,
    to_canon,
    unmapped_labels,
)

# Format / storefront English genres — never enter tags_canon.
EN_GENRE_NOISE: frozenset[str] = frozenset(
    {
        "hi-def",
        "hi def",
        "hd",
        "high definition",
        "vr",
        "vr exclusive",
        "4k",
        "8k",
        "featured actress",
        "exclusive distribution",
        "exclusive",
        "digital mosaic",  # format; keep 数位马赛克 only if from javdb intentionally — drop EN format twin as low-signal
        "minimal mosaic",
        "soy",
    }
)

# Keep digital/minimal mosaic out of *external* merge only (JavDB may still have 数位马赛克).
_EXTERNAL_FORMAT = EN_GENRE_NOISE | {
    "digital mosaic",
    "minimal mosaic",
    "mosaic less",
    "uncensored leak",
}


@dataclass
class EnrichResult:
    source: str
    number: str
    ok: bool = True
    genres: list[str] = field(default_factory=list)  # raw from source
    genres_clean: list[str] = field(default_factory=list)
    unmapped_genres: list[str] = field(default_factory=list)
    plot: str | None = None
    title_en: str | None = None
    title_ja: str | None = None
    maker: str | None = None
    series: str | None = None
    error: str | None = None

    def __post_init__(self) -> None:
        if self.genres and not self.genres_clean:
            self.genres_clean = filter_genres(self.genres, known_only=True)
        if self.genres and not self.unmapped_genres:
            self.unmapped_genres = unmapped_labels(self.genres)
        if self.plot and not is_quality_plot(self.plot):
            self.plot = None


def filter_genres(genres: Iterable[str], *, known_only: bool = True) -> list[str]:
    """Drop empty/noise/format labels; preserve order, unique.

    known_only (default True for external): keep only genres that map to a
    defined canon cluster — rejects free-form junk like \"Nymphomaniac\" unless mapped.
    """
    out: list[str] = []
    seen: set[str] = set()
    for g in genres:
        raw = str(g or "").strip()
        if not raw:
            continue
        n = normalize_label(raw)
        if not n or is_noise(raw) or n in _EXTERNAL_FORMAT or raw.lower() in _EXTERNAL_FORMAT:
            continue
        if n.replace("-", " ") in {x.replace("-", " ") for x in _EXTERNAL_FORMAT}:
            continue
        if known_only and to_canon(raw, known_only=True) is None:
            continue
        key = n
        if key in seen:
            continue
        seen.add(key)
        out.append(raw)
    return out


def map_genres_to_canons(genres: Iterable[str]) -> set[str]:
    cleaned = filter_genres(genres, known_only=True)
    out: set[str] = set()
    for g in cleaned:
        c = to_canon(g, known_only=True)
        if c:
            out.add(c)
    return out


_PLOT_BOILERPLATE = (
    "jav database is the largest",
    "jav database allows",
    "largest database of japanese adult",
    "cookie",
    "sign in",
    "subscribe",
    "document.addeventlistener",
    "function()",
    "function (",
    "domcontentloaded",
    "javascript:",
    "window.",
    "queryselector",
)


def clean_plot_text(text: str | None) -> str | None:
    if not text:
        return None
    t = re.sub(r"\s+", " ", str(text)).strip()
    t = re.sub(r"^(title|about)\s*:\s*", "", t, flags=re.I).strip()
    return t or None


def is_quality_plot(text: str | None, *, min_len: int = 40) -> bool:
    t = clean_plot_text(text)
    if not t:
        return False
    if len(t) < min_len:
        return False
    low = t.lower()
    if any(b in low for b in _PLOT_BOILERPLATE):
        return False
    # reject code / nav dumps
    if low.count("http") >= 2:
        return False
    if low.count("{") + low.count("}") >= 2:
        return False
    if ";" in t and ("=" in t or "function" in low):
        return False
    # require some natural language signal (letters + spaces)
    letters = sum(ch.isalpha() for ch in t)
    if letters < min_len * 0.5:
        return False
    return True


def _field_empty(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    if isinstance(v, (list, dict)):
        return len(v) == 0
    return False


def merge_enrich_into_movie(
    movie: dict[str, Any],
    *results: EnrichResult | None,
) -> dict[str, Any]:
    """Return a new movie dict with union tags + best plot/title_en.

    - tags: JavDB tags kept; external genres appended as name-only dicts
      (only cleaned genres that map to a non-noise canon).
    - tags_canon: union of all canons.
    - plot: first quality enrich plot (summary only filled if empty).
    - title_en / maker / series: fill only when movie field empty.
    - never overwrite id/number.
    """
    out = dict(movie)
    base_tags = list(movie.get("tags") or [])
    if not isinstance(base_tags, list):
        base_tags = []

    existing_names = set()
    for t in base_tags:
        if isinstance(t, dict) and t.get("name") is not None:
            existing_names.add(normalize_label(str(t["name"])))
        elif isinstance(t, str):
            existing_names.add(normalize_label(t))

    extra_tags: list[dict[str, str]] = []
    plots: list[tuple[str, str]] = []  # (plot, source)
    title_en = None
    maker = None
    series = None
    sources: list[str] = []
    unmapped: list[str] = []
    unmapped_seen: set[str] = set()
    have_canons = set(canonize_movie_tags(base_tags))

    for res in results:
        if not res or not res.ok:
            continue
        sources.append(res.source)
        for g in res.genres_clean or filter_genres(res.genres, known_only=True):
            c = to_canon(g, known_only=True)
            if not c:
                continue
            nl = normalize_label(g)
            if nl in existing_names:
                continue
            if c in have_canons:
                continue
            existing_names.add(nl)
            have_canons.add(c)
            extra_tags.append({"name": g, "source": res.source})
        for u in res.unmapped_genres or unmapped_labels(res.genres or []):
            key = normalize_label(u)
            if key and key not in unmapped_seen:
                unmapped_seen.add(key)
                unmapped.append(u)
        if is_quality_plot(res.plot):
            cp = clean_plot_text(res.plot)
            if cp:
                plots.append((cp, res.source))
        if res.title_en and not title_en:
            title_en = res.title_en.strip()
        if res.maker and not maker:
            maker = str(res.maker).strip()
        if res.series and not series:
            series = str(res.series).strip()

    merged_tags = base_tags + extra_tags
    out["tags"] = merged_tags
    out["tags_canon"] = sorted(have_canons)
    out["enrich_sources"] = sources
    out["unmapped_genres"] = unmapped

    summary = str(movie.get("summary") or "").strip()
    if plots:
        out["plot"] = plots[0][0]
        out["plot_source"] = plots[0][1]
        if not summary:
            out["summary"] = plots[0][0]
    if title_en and _field_empty(movie.get("title_en")):
        out["title_en"] = title_en
    if maker and _field_empty(movie.get("maker")):
        out["maker"] = maker
    if series and _field_empty(movie.get("series")):
        out["series"] = series
    # never clobber identity
    if movie.get("id") is not None:
        out["id"] = movie["id"]
    if movie.get("number") is not None:
        out["number"] = movie["number"]
    return out


class _GenreAndPlotParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._parts: list[str] = []
        self.title = ""
        self._in_title = False
        self._in_p = False
        self._p_parts: list[str] = []
        self.paragraphs: list[str] = []
        self._in_h2 = False
        self._h2 = ""
        self._after_about = False
        self._about_paras: list[str] = []
        self._skip_depth = 0  # script/style
        self.og_title = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "noscript"):
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        ad = {k: (v or "") for k, v in attrs}
        if tag == "a" and "href" in ad:
            self._href = ad.get("href")
            self._parts = []
        elif tag == "title":
            self._in_title = True
            self._parts = []
        elif tag == "meta":
            prop = (ad.get("property") or ad.get("name") or "").lower()
            if prop in ("og:title", "twitter:title") and ad.get("content"):
                if not self.og_title:
                    self.og_title = ad["content"].strip()
        elif tag == "p":
            self._in_p = True
            self._p_parts = []
        elif tag in ("h2", "h3"):
            self._in_h2 = True
            self._h2 = ""

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript"):
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag == "a" and self._href is not None:
            text = "".join(self._parts).strip()
            self.links.append((self._href, text))
            self._href = None
            self._parts = []
        elif tag == "title":
            self.title = "".join(self._parts).strip()
            self._in_title = False
            self._parts = []
        elif tag == "p" and self._in_p:
            para = re.sub(r"\s+", " ", "".join(self._p_parts)).strip()
            if para:
                self.paragraphs.append(para)
                if self._after_about:
                    self._about_paras.append(para)
            self._in_p = False
            self._p_parts = []
        elif tag in ("h2", "h3") and self._in_h2:
            if re.search(r"about", self._h2, re.I):
                self._after_about = True
            self._in_h2 = False

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._href is not None or self._in_title:
            self._parts.append(data)
        if self._in_p:
            self._p_parts.append(data)
        if self._in_h2:
            self._h2 += data


_TITLE_FUNCTION_WORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "of",
        "in",
        "on",
        "at",
        "to",
        "for",
        "with",
        "and",
        "or",
        "by",
        "from",
        "into",
        "about",
        "as",
    }
)


def _looks_like_person_name(text: str) -> bool:
    """Heuristic: 'Arina Arata' yes; 'Absolute Domain of a Schoolgirl' no."""
    t = re.sub(r"\s+", " ", (text or "").strip())
    if not t:
        return True
    words = t.split(" ")
    if any(w.lower().strip(".,!'") in _TITLE_FUNCTION_WORDS for w in words):
        return False
    # 1–3 Capitalized tokens without function words → likely actor
    if 1 <= len(words) <= 3 and all(
        re.match(r"^[A-Z][a-zA-Z'.-]+$", w) for w in words
    ):
        return True
    return False


def _extract_title_en(*, page_title: str, og_title: str, number: str) -> str | None:
    candidates: list[str] = []
    for raw in (page_title, og_title):
        if not raw:
            continue
        parts = [x.strip() for x in raw.split(" - ") if x.strip()]
        if not parts:
            continue
        if parts[-1].lower().startswith("jav"):
            parts = parts[:-1]
        if not parts:
            continue
        # drop leading number segment
        num_compact = re.sub(r"[\s_-]", "", (number or "").upper())
        first_compact = re.sub(r"[\s_-]", "", parts[0].upper())
        if number and first_compact == num_compact:
            parts = parts[1:]
        elif re.match(r"^[A-Z]{2,10}-?\d{2,5}$", parts[0].upper().replace(" ", "")):
            parts = parts[1:]
        mid = " - ".join(parts).strip()
        if mid:
            candidates.append(mid)
    for mid in candidates:
        if _looks_like_person_name(mid):
            continue
        if len(mid) < 4:
            continue
        return mid
    return None


def parse_javdatabase_html(html: str, *, number: str = "") -> dict[str, Any]:
    """Parse javdatabase movie page → genres, plot, title_en, maker, series."""
    p = _GenreAndPlotParser()
    p.feed(html)
    genres: list[str] = []
    seen: set[str] = set()
    maker: str | None = None
    series: str | None = None
    for href, text in p.links:
        if not text or len(text) > 80:
            continue
        h = href.lower()
        t = text.strip()
        if "/makers/" in h or "/maker/" in h:
            if not maker and t.lower() not in {"maker", "makers", "studio"}:
                maker = t
            continue
        if "/series/" in h:
            if not series and t.lower() not in {"series"}:
                series = t
            continue
        if "/genres/" not in h and "/genre/" not in h:
            continue
        if t.lower() in {"genre", "genres"}:
            continue
        key = normalize_label(t)
        if key in seen:
            continue
        seen.add(key)
        genres.append(t)

    plot = None
    if p._about_paras:
        cand = " ".join(p._about_paras[:3]).strip()
        if is_quality_plot(cand):
            plot = cand
    if not plot:
        paras = [x for x in p.paragraphs if is_quality_plot(x)]
        if paras:
            plot = max(paras, key=len)

    title_en = _extract_title_en(
        page_title=p.title, og_title=p.og_title, number=number
    )

    return {
        "number": number,
        "title": p.title,
        "genres": genres,
        "plot": plot,
        "title_en": title_en,
        "maker": maker,
        "series": series,
    }
