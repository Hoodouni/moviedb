"""javdatabase.com provider — genres + About plot (quality-filtered)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from moviedb.db import normalize_number
from moviedb.enrich import (
    EnrichResult,
    clean_plot_text,
    filter_genres,
    is_quality_plot,
    parse_javdatabase_html,
)
from moviedb.tag_canon import unmapped_labels

DEFAULT_CACHE_DIR = Path.home() / ".config" / "moviedb" / "enrich" / "javdatabase"


class JavdatabaseProvider:
    name = "javdatabase"
    base = "https://www.javdatabase.com"

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        cache_dir: Path | None = DEFAULT_CACHE_DIR,
        timeout: float = 30.0,
        user_agent: str = "moviedb-enrich/1.0 (+personal research)",
    ) -> None:
        self.cache_dir = cache_dir
        if cache_dir:
            cache_dir.mkdir(parents=True, exist_ok=True)
        self._client = httpx.Client(
            timeout=timeout,
            transport=transport,
            headers={"user-agent": user_agent, "accept-language": "en-US,en;q=0.9"},
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> JavdatabaseProvider:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _url(self, number: str) -> str:
        slug = normalize_number(number).lower()
        return f"{self.base}/movies/{slug}/"

    def _cache_path(self, number: str) -> Path | None:
        if not self.cache_dir:
            return None
        safe = normalize_number(number).replace("/", "_")
        return self.cache_dir / f"{safe}.html"

    def fetch(self, number: str, *, use_cache: bool = True) -> EnrichResult | None:
        number = normalize_number(number.strip()) if number.strip() else ""
        if not number:
            return EnrichResult(
                source=self.name, number=number, ok=False, error="empty number"
            )
        html: str | None = None
        cp = self._cache_path(number) if use_cache else None
        if cp and cp.is_file() and cp.stat().st_size > 500:
            html = cp.read_text(encoding="utf-8", errors="replace")
        if html is None:
            try:
                r = self._client.get(self._url(number))
            except httpx.HTTPError as e:
                return EnrichResult(
                    source=self.name, number=number, ok=False, error=str(e)
                )
            if r.status_code == 404:
                return EnrichResult(
                    source=self.name, number=number, ok=False, error="not found"
                )
            if r.status_code >= 400:
                return EnrichResult(
                    source=self.name,
                    number=number,
                    ok=False,
                    error=f"HTTP {r.status_code}",
                )
            html = r.text
            if cp and len(html) > 500:
                cp.write_text(html, encoding="utf-8")

        parsed = parse_javdatabase_html(html, number=number)
        genres = list(parsed.get("genres") or [])
        clean = filter_genres(genres, known_only=True)
        unmapped = unmapped_labels(genres)
        plot = clean_plot_text(parsed.get("plot"))
        if not is_quality_plot(plot):
            plot = None
        maker = parsed.get("maker")
        series = parsed.get("series")
        title_en = parsed.get("title_en")
        # quality gate: need at least one mapped genre or a real plot
        if not clean and not plot:
            return EnrichResult(
                source=self.name,
                number=number,
                ok=False,
                genres=genres,
                genres_clean=[],
                unmapped_genres=unmapped,
                maker=maker,
                series=series,
                title_en=title_en,
                error="no quality genres/plot",
            )
        return EnrichResult(
            source=self.name,
            number=number,
            ok=True,
            genres=genres,
            genres_clean=clean,
            unmapped_genres=unmapped,
            plot=plot,
            title_en=title_en,
            maker=maker,
            series=series,
        )
