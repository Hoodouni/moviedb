"""Minimal Emby/Jellyfin-style NFO + poster export."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.dom import minidom

from moviedb.client import JavdbClient
from moviedb.media import download_image


def _text(el: ET.Element, tag: str, value: Any) -> None:
    if value is None or value == "":
        return
    child = ET.SubElement(el, tag)
    child.text = str(value)


def movie_to_nfo(movie: dict[str, Any]) -> str:
    root = ET.Element("movie")
    _text(root, "title", movie.get("title") or movie.get("name"))
    _text(root, "originaltitle", movie.get("title"))
    _text(root, "sorttitle", movie.get("number"))
    _text(root, "plot", movie.get("description") or movie.get("summary"))
    _text(root, "outline", movie.get("description") or movie.get("summary"))
    _text(root, "premiered", (movie.get("release_date") or "")[:10])
    _text(root, "year", str(movie.get("release_date") or "")[:4])
    _text(root, "runtime", movie.get("duration") or movie.get("time"))
    _text(root, "mpaa", "XXX")
    _text(root, "uniqueid", movie.get("number"))
    uid = ET.SubElement(root, "uniqueid", type="javdb", default="true")
    uid.text = str(movie.get("id") or "")

    actors = movie.get("actors") or movie.get("performers") or []
    if isinstance(actors, list):
        for a in actors:
            if isinstance(a, dict):
                an = ET.SubElement(root, "actor")
                _text(an, "name", a.get("name") or a.get("name_zht"))
                _text(an, "type", "Actor")
            elif isinstance(a, str):
                an = ET.SubElement(root, "actor")
                _text(an, "name", a)

    tags = movie.get("tags") or movie.get("genres") or []
    if isinstance(tags, list):
        for t in tags:
            if isinstance(t, dict):
                _text(root, "genre", t.get("name") or t.get("id"))
            elif isinstance(t, str):
                _text(root, "genre", t)

    makers = movie.get("makers") or movie.get("maker")
    if isinstance(makers, dict):
        _text(root, "studio", makers.get("name"))
    elif isinstance(makers, list) and makers:
        m0 = makers[0]
        if isinstance(m0, dict):
            _text(root, "studio", m0.get("name"))
        else:
            _text(root, "studio", m0)
    elif isinstance(makers, str):
        _text(root, "studio", makers)

    rough = ET.tostring(root, encoding="utf-8")
    pretty = minidom.parseString(rough).toprettyxml(indent="  ", encoding="utf-8")
    return pretty.decode("utf-8")


def _safe_name(number: str) -> str:
    s = re.sub(r"[^\w.\-]+", "_", number.strip()) or "movie"
    return s


def export_nfo(
    client: JavdbClient,
    movie_id: str,
    out_dir: Path,
    *,
    with_poster: bool = True,
) -> dict[str, str]:
    env = client.movie(movie_id)
    data = env.data or {}
    movie = data.get("movie") if isinstance(data, dict) else None
    if not isinstance(movie, dict):
        movie = data if isinstance(data, dict) else {}
    number = str(movie.get("number") or movie_id)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    base = _safe_name(number)
    nfo_path = out_dir / f"{base}.nfo"
    nfo_path.write_text(movie_to_nfo(movie), encoding="utf-8")
    result = {"nfo": str(nfo_path), "number": number, "id": str(movie.get("id") or movie_id)}

    if with_poster:
        cover = (
            movie.get("cover_url")
            or movie.get("image")
            or movie.get("image_url")
            or movie.get("big_cover_url")
        )
        if isinstance(cover, str) and cover.startswith("http"):
            poster = out_dir / f"{base}-poster.jpg"

            def fetch(u: str) -> bytes:
                r = client._client.get(
                    u,
                    headers={
                        "user-agent": client.config.user_agent,
                        "accept-language": client.config.accept_language,
                    },
                )
                r.raise_for_status()
                return r.content

            download_image(cover, poster, fetch)
            result["poster"] = str(poster)
    return result
