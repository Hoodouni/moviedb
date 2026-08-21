"""L1 local library: ownership index + sync cursors + movie tag cache."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Iterable

from moviedb.tag_canon import canonize_movie_tags, to_canon, normalize_label

DEFAULT_DB_PATH = Path.home() / ".config" / "moviedb" / "library.db"

# 番号: PREFIX-123 / FC2-PPV-123456 / 纯数字少见
_NUMBER_RE = re.compile(
    r"(?i)\b("
    r"[A-Z]{2,10}-?\d{2,5}"
    r"|FC2-?(?:PPV-?)?\d{5,8}"
    r")\b"
)

_VIDEO_EXT = {
    ".mp4",
    ".mkv",
    ".avi",
    ".wmv",
    ".ts",
    ".m2ts",
    ".iso",
    ".mov",
    ".flv",
}


def connect(path: Path | None = None) -> sqlite3.Connection:
    p = path or DEFAULT_DB_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    init_schema(conn)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS files (
            number TEXT NOT NULL,
            path TEXT NOT NULL PRIMARY KEY,
            size INTEGER,
            mtime REAL
        );
        CREATE INDEX IF NOT EXISTS idx_files_number ON files(number);

        CREATE TABLE IF NOT EXISTS sync_cursors (
            actor_id TEXT PRIMARY KEY,
            last_release TEXT,
            last_sync_at REAL
        );

        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT
        );

        CREATE TABLE IF NOT EXISTS movies (
            id TEXT PRIMARY KEY,
            number TEXT,
            title TEXT,
            release_date TEXT,
            score REAL,
            has_cnsub INTEGER,
            magnets_count INTEGER,
            ranking INTEGER,
            tags_json TEXT,
            cached_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_movies_number ON movies(number);

        CREATE TABLE IF NOT EXISTS movie_tags (
            movie_id TEXT NOT NULL,
            canon TEXT NOT NULL,
            PRIMARY KEY (movie_id, canon),
            FOREIGN KEY (movie_id) REFERENCES movies(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_movie_tags_canon ON movie_tags(canon);
        """
    )
    conn.execute(
        "INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', '1')"
    )
    row = conn.execute(
        "SELECT value FROM meta WHERE key='schema_version'"
    ).fetchone()
    ver = str(row["value"]) if row else "1"
    if ver < "2":
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', '2')"
        )
        ver = "2"
    # v3: enrich fields on movies
    _ensure_movies_enrich_columns(conn)
    if ver < "3":
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', '3')"
        )
    conn.commit()


def _ensure_movies_enrich_columns(conn: sqlite3.Connection) -> None:
    """ALTER movies for plot/title_en/enrich_* (idempotent)."""
    cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(movies)").fetchall()}
    if not cols:
        return
    for col, typ in (
        ("plot", "TEXT"),
        ("plot_source", "TEXT"),
        ("title_en", "TEXT"),
        ("enrich_json", "TEXT"),
        ("enriched_at", "REAL"),
    ):
        if col not in cols:
            conn.execute(f"ALTER TABLE movies ADD COLUMN {col} {typ}")


def normalize_number(raw: str) -> str:
    s = raw.strip().upper().replace("_", "-")
    s = re.sub(r"\s+", "", s)
    # FC2PPV123 -> FC2-PPV-123
    m = re.match(r"FC2-?PPV-?(\d+)", s, re.I)
    if m:
        return f"FC2-PPV-{m.group(1)}"
    m = re.match(r"FC2-?(\d{5,})", s, re.I)
    if m:
        return f"FC2-{m.group(1)}"
    m = re.match(r"([A-Z]{2,10})-?(\d{2,5})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    return s


def extract_number(name: str) -> str | None:
    m = _NUMBER_RE.search(name)
    if not m:
        return None
    return normalize_number(m.group(1))


def scan_path(conn: sqlite3.Connection, root: Path) -> int:
    """Index video files under root. Returns rows upserted."""
    root = root.expanduser().resolve()
    n = 0
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in _VIDEO_EXT:
            continue
        num = extract_number(p.name) or extract_number(str(p.parent.name))
        if not num:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        conn.execute(
            """
            INSERT INTO files(number, path, size, mtime)
            VALUES(?, ?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET
              number=excluded.number,
              size=excluded.size,
              mtime=excluded.mtime
            """,
            (num, str(p), st.st_size, st.st_mtime),
        )
        n += 1
    conn.commit()
    return n


def owned_numbers(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT DISTINCT number FROM files").fetchall()
    return {str(r["number"]).upper() for r in rows}


def status(conn: sqlite3.Connection) -> dict[str, int | str]:
    files = conn.execute("SELECT COUNT(*) AS c FROM files").fetchone()["c"]
    nums = conn.execute("SELECT COUNT(DISTINCT number) AS c FROM files").fetchone()[
        "c"
    ]
    cursors = conn.execute("SELECT COUNT(*) AS c FROM sync_cursors").fetchone()["c"]
    movies = conn.execute("SELECT COUNT(*) AS c FROM movies").fetchone()["c"]
    tag_rows = conn.execute("SELECT COUNT(*) AS c FROM movie_tags").fetchone()["c"]
    with_plot = conn.execute(
        "SELECT COUNT(*) AS c FROM movies "
        "WHERE plot IS NOT NULL AND TRIM(plot) != ''"
    ).fetchone()["c"]
    return {
        "files": files,
        "numbers": nums,
        "sync_cursors": cursors,
        "movies_cached": movies,
        "movie_tag_rows": tag_rows,
        "movies_with_plot": with_plot,
    }


def count_cached_movies(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) AS c FROM movies").fetchone()["c"])


def _movie_enrich_payload(
    movie: dict[str, Any],
) -> tuple[str | None, str | None, str | None, str | None, float | None]:
    """Extract plot/title_en/enrich_json/enriched_at for upsert.

    Missing enrich keys → None (SQL COALESCE keeps previous row values).
    """
    plot = movie.get("plot")
    plot_s = str(plot).strip() if plot else None
    if plot_s == "":
        plot_s = None

    plot_source = movie.get("plot_source")
    plot_source_s = str(plot_source).strip() if plot_source else None
    if plot_source_s == "":
        plot_source_s = None

    title_en = movie.get("title_en")
    title_en_s = str(title_en).strip() if title_en else None
    if title_en_s == "":
        title_en_s = None

    enrich_json_s: str | None = None
    raw_ej = movie.get("enrich_json")
    if isinstance(raw_ej, str) and raw_ej.strip():
        enrich_json_s = raw_ej
    elif isinstance(raw_ej, dict):
        enrich_json_s = json.dumps(raw_ej, ensure_ascii=False)
    elif (
        movie.get("enrich_sources") is not None
        or movie.get("unmapped_genres") is not None
        or movie.get("tags_canon") is not None
    ):
        payload: dict[str, Any] = {}
        if movie.get("enrich_sources") is not None:
            payload["enrich_sources"] = list(movie.get("enrich_sources") or [])
        if movie.get("unmapped_genres") is not None:
            payload["unmapped_genres"] = list(movie.get("unmapped_genres") or [])
        if movie.get("tags_canon") is not None:
            payload["tags_canon"] = list(movie.get("tags_canon") or [])
        if payload:
            enrich_json_s = json.dumps(payload, ensure_ascii=False)

    has_enrich = any(
        (
            plot_s,
            plot_source_s,
            title_en_s,
            enrich_json_s,
            movie.get("enrich_sources") is not None,
            movie.get("unmapped_genres") is not None,
        )
    )
    enriched_at = time.time() if has_enrich else None
    return plot_s, plot_source_s, title_en_s, enrich_json_s, enriched_at


def cache_movie_detail(
    conn: sqlite3.Connection,
    movie: dict[str, Any],
    *,
    ranking: int | None = None,
) -> str:
    """Upsert one detail movie + canon tags. Returns movie id."""
    mid = str(movie.get("id") or "").strip()
    if not mid:
        raise ValueError("movie.id required")
    tags = movie.get("tags") or []
    canons = sorted(canonize_movie_tags(tags))
    if movie.get("tags_canon"):
        # union precomputed canons from enrich merge
        for c in movie.get("tags_canon") or []:
            cs = str(c).strip()
            if cs and cs not in canons:
                canons.append(cs)
        canons = sorted(canons)
    number = movie.get("number")
    if number:
        number = normalize_number(str(number))
    title = movie.get("title")
    release = str(movie.get("release_date") or "")[:10] or None
    score = movie.get("score")
    has_cnsub = movie.get("has_cnsub")
    magnets = movie.get("magnets_count")
    rank = ranking if ranking is not None else movie.get("ranking")
    now = time.time()
    plot_s, plot_source_s, title_en_s, enrich_json_s, enriched_at = (
        _movie_enrich_payload(movie)
    )
    conn.execute(
        """
        INSERT INTO movies(
          id, number, title, release_date, score, has_cnsub,
          magnets_count, ranking, tags_json, cached_at,
          plot, plot_source, title_en, enrich_json, enriched_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET
          number=excluded.number,
          title=excluded.title,
          release_date=excluded.release_date,
          score=excluded.score,
          has_cnsub=excluded.has_cnsub,
          magnets_count=excluded.magnets_count,
          ranking=COALESCE(excluded.ranking, movies.ranking),
          tags_json=excluded.tags_json,
          cached_at=excluded.cached_at,
          plot=COALESCE(excluded.plot, movies.plot),
          plot_source=COALESCE(excluded.plot_source, movies.plot_source),
          title_en=COALESCE(excluded.title_en, movies.title_en),
          enrich_json=COALESCE(excluded.enrich_json, movies.enrich_json),
          enriched_at=COALESCE(excluded.enriched_at, movies.enriched_at)
        """,
        (
            mid,
            number,
            title,
            release,
            float(score) if score is not None else None,
            1 if has_cnsub else (0 if has_cnsub is not None else None),
            int(magnets) if magnets is not None else None,
            int(rank) if rank is not None else None,
            json.dumps(tags, ensure_ascii=False),
            now,
            plot_s,
            plot_source_s,
            title_en_s,
            enrich_json_s,
            enriched_at,
        ),
    )
    conn.execute("DELETE FROM movie_tags WHERE movie_id=?", (mid,))
    conn.executemany(
        "INSERT OR IGNORE INTO movie_tags(movie_id, canon) VALUES(?, ?)",
        [(mid, c) for c in canons],
    )
    conn.commit()
    return mid


def search_by_canons(
    conn: sqlite3.Connection,
    query_tags: list[str],
    *,
    mode: str = "all",
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Local multi-tag search over cached movies.

    mode=all: movie must have every query canon.
    mode=any: movie has at least one.
    """
    canons: list[str] = []
    for t in query_tags:
        c = to_canon(t) or normalize_label(t)
        if c and c not in canons:
            canons.append(c)
    if not canons:
        return []
    mode = (mode or "all").lower()
    limit = max(1, int(limit))

    if mode == "any":
        placeholders = ",".join("?" * len(canons))
        sql = f"""
            SELECT m.*, GROUP_CONCAT(mt.canon, ',') AS canons
            FROM movies m
            JOIN movie_tags mt ON mt.movie_id = m.id
            WHERE mt.canon IN ({placeholders})
            GROUP BY m.id
            ORDER BY m.ranking IS NULL, m.ranking, m.release_date DESC
            LIMIT ?
        """
        rows = conn.execute(sql, [*canons, limit]).fetchall()
    else:
        # AND: each canon must appear
        joins = []
        params: list[Any] = []
        for i, c in enumerate(canons):
            alias = f"t{i}"
            joins.append(
                f"JOIN movie_tags {alias} ON {alias}.movie_id = m.id AND {alias}.canon = ?"
            )
            params.append(c)
        sql = f"""
            SELECT m.*, (
              SELECT GROUP_CONCAT(mt.canon, ',') FROM movie_tags mt WHERE mt.movie_id = m.id
            ) AS canons
            FROM movies m
            {' '.join(joins)}
            ORDER BY m.ranking IS NULL, m.ranking, m.release_date DESC
            LIMIT ?
        """
        params.append(limit)
        rows = conn.execute(sql, params).fetchall()

    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "id": r["id"],
                "number": r["number"],
                "title": r["title"],
                "release_date": r["release_date"],
                "score": r["score"],
                "has_cnsub": bool(r["has_cnsub"]) if r["has_cnsub"] is not None else None,
                "magnets_count": r["magnets_count"],
                "ranking": r["ranking"],
                "canons": [x for x in str(r["canons"] or "").split(",") if x],
                "cached_at": r["cached_at"],
            }
        )
    return out


def gc_missing(conn: sqlite3.Connection) -> int:
    rows = conn.execute("SELECT path FROM files").fetchall()
    gone = 0
    for r in rows:
        if not Path(r["path"]).is_file():
            conn.execute("DELETE FROM files WHERE path=?", (r["path"],))
            gone += 1
    conn.commit()
    return gone


def set_cursor(conn: sqlite3.Connection, actor_id: str, last_release: str) -> None:
    conn.execute(
        """
        INSERT INTO sync_cursors(actor_id, last_release, last_sync_at)
        VALUES(?, ?, ?)
        ON CONFLICT(actor_id) DO UPDATE SET
          last_release=excluded.last_release,
          last_sync_at=excluded.last_sync_at
        """,
        (actor_id, last_release, time.time()),
    )
    conn.commit()


def get_cursor(conn: sqlite3.Connection, actor_id: str) -> str | None:
    row = conn.execute(
        "SELECT last_release FROM sync_cursors WHERE actor_id=?", (actor_id,)
    ).fetchone()
    return str(row["last_release"]) if row else None


def filter_owned(
    movies: Iterable[dict],
    owned: set[str],
    *,
    mode: str | None,
) -> list[dict]:
    """mode: owned|missing|None."""
    if not mode:
        return list(movies)
    out: list[dict] = []
    for m in movies:
        num = normalize_number(str(m.get("number") or ""))
        has = num.upper() in owned if num else False
        if mode == "owned" and has:
            out.append(m)
        elif mode == "missing" and not has:
            out.append(m)
    return out
