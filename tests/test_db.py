import sqlite3
from pathlib import Path

from moviedb.db import (
    connect,
    extract_number,
    filter_owned,
    init_schema,
    normalize_number,
    scan_path,
    status,
)


def test_normalize_number():
    assert normalize_number("ssis001") == "SSIS-001"
    assert normalize_number("SSIS-001") == "SSIS-001"
    assert normalize_number("fc2-ppv-1234567") == "FC2-PPV-1234567"


def test_extract_number_from_filename():
    assert extract_number("SSIS-001.mp4") == "SSIS-001"
    assert extract_number("[xxx] ssis-589 cd1.mkv") == "SSIS-589"


def test_scan_and_owned(tmp_path: Path):
    (tmp_path / "SSIS-001.mp4").write_bytes(b"x")
    (tmp_path / "noise.txt").write_text("no")
    sub = tmp_path / "lib"
    sub.mkdir()
    (sub / "IPZZ-934-C.mkv").write_bytes(b"y")
    conn = connect(tmp_path / "lib.db")
    n = scan_path(conn, tmp_path)
    assert n >= 2
    st = status(conn)
    assert st["files"] >= 2
    assert "movies_with_plot" in st
    assert st["movies_with_plot"] == 0
    owned = {r["number"] for r in conn.execute("SELECT number FROM files")}
    assert "SSIS-001" in owned
    movies = [
        {"id": "1", "number": "SSIS-001"},
        {"id": "2", "number": "NOPE-001"},
    ]
    missing = filter_owned(movies, {n.upper() for n in owned}, mode="missing")
    assert [m["number"] for m in missing] == ["NOPE-001"]


def test_connect_migrates_old_schema_to_v3(tmp_path: Path):
    """旧库（schema_version=2，无 enrich 列）connect 后迁移出新列。"""
    db_path = tmp_path / "old.db"
    raw = sqlite3.connect(str(db_path))
    raw.executescript(
        """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE files (
            number TEXT NOT NULL,
            path TEXT NOT NULL PRIMARY KEY,
            size INTEGER,
            mtime REAL
        );
        CREATE TABLE sync_cursors (
            actor_id TEXT PRIMARY KEY,
            last_release TEXT,
            last_sync_at REAL
        );
        CREATE TABLE movies (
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
        CREATE TABLE movie_tags (
            movie_id TEXT NOT NULL,
            canon TEXT NOT NULL,
            PRIMARY KEY (movie_id, canon)
        );
        INSERT INTO meta(key, value) VALUES('schema_version', '2');
        INSERT INTO movies(id, number, title, tags_json, cached_at)
        VALUES('old1', 'OLD-1', 'legacy', '[]', 1.0);
        """
    )
    raw.commit()
    raw.close()

    conn = connect(db_path)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(movies)").fetchall()}
    for name in ("plot", "plot_source", "title_en", "enrich_json", "enriched_at"):
        assert name in cols, f"missing column {name}"
    ver = conn.execute(
        "SELECT value FROM meta WHERE key='schema_version'"
    ).fetchone()["value"]
    assert ver == "3"
    # 旧行仍可读
    row = conn.execute("SELECT id, plot FROM movies WHERE id='old1'").fetchone()
    assert row["id"] == "old1"
    assert row["plot"] is None
    st = status(conn)
    assert st["movies_cached"] == 1
    assert st["movies_with_plot"] == 0


def test_new_db_schema_version_is_3(tmp_path: Path):
    conn = connect(tmp_path / "new.db")
    ver = conn.execute(
        "SELECT value FROM meta WHERE key='schema_version'"
    ).fetchone()["value"]
    assert ver == "3"
    cols = {r[1] for r in conn.execute("PRAGMA table_info(movies)").fetchall()}
    for name in ("plot", "plot_source", "title_en", "enrich_json", "enriched_at"):
        assert name in cols
