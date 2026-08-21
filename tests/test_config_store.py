from pathlib import Path

from moviedb.config_store import (
    add_exclude,
    config_get,
    config_set,
    load_config,
    save_config,
)


def test_config_roundtrip(tmp_path: Path):
    p = tmp_path / "config.json"
    cfg = load_config(p)
    config_set(cfg, "qb.url", "http://localhost:9999")
    add_exclude(cfg, "actor", "A5yq")
    save_config(cfg, p)
    cfg2 = load_config(p)
    assert config_get(cfg2, "qb.url") == "http://localhost:9999"
    assert "A5yq" in cfg2["exclude_actors"]
