from pathlib import Path

import pytest

from moviedb.agent_files import (
    parse_agent_md,
    dump_agent_md,
    ensure_factory,
    list_agents,
    load_agent,
    save_agent,
    delete_agent,
    list_skills,
    load_skill,
)


SAMPLE = """---
id: finder
name: 找片
model: grok-4.6
max_steps: 8
web_search: true
allow_write: false
tools:
  - search
  - works
  - movie_get
  - movie_reviews
  - actor_get
  - tag_search
  - show_cards
  - shell
  - queue_add
skills:
  - brutal-pick
---

你是找片助手。
"""


def test_parse_drops_unknown_and_write_tools_when_disallowed():
    spec = parse_agent_md(SAMPLE, stem="finder")
    assert spec.id == "finder"
    assert spec.name == "找片"
    assert spec.model == "grok-4.6"
    assert spec.max_steps == 8
    assert spec.web_search is True
    assert spec.allow_write is False
    assert spec.skills == ["brutal-pick"]
    assert "search" in spec.tools
    assert "works" in spec.tools
    assert "show_cards" in spec.tools
    assert "shell" not in spec.tools
    assert "queue_add" not in spec.tools
    assert "shell" in spec.dropped_tools
    assert "queue_add" in spec.dropped_tools
    assert "找片助手" in spec.prompt


def test_parse_keeps_write_tools_when_allowed():
    text = SAMPLE.replace("allow_write: false", "allow_write: true")
    spec = parse_agent_md(text, stem="finder")
    assert spec.allow_write is True
    assert "queue_add" in spec.tools
    assert "queue_add" not in spec.dropped_tools


def test_dump_roundtrip_keeps_prompt_and_id():
    spec = parse_agent_md(SAMPLE, stem="finder")
    dumped = dump_agent_md(spec)
    again = parse_agent_md(dumped, stem="finder")
    assert again.id == "finder"
    assert again.name == "找片"
    assert "找片助手" in again.prompt
    assert again.web_search is True


def test_invalid_id_raises():
    with pytest.raises(ValueError):
        parse_agent_md("---\nid: NOPE\nname: x\n---\nhi\n", stem="nope")


def test_factory_seeds_finder_and_brutal_pick_once(tmp_path: Path):
    ensure_factory(tmp_path)
    ids = [a.id for a in list_agents(tmp_path)]
    assert "finder" in ids
    skill = load_skill(tmp_path, "brutal-pick")
    assert skill["name"] == "brutal-pick"
    assert "最惨" in skill["description"]
    names = [s["name"] for s in list_skills(tmp_path)]
    assert "brutal-pick" in names

    finder = tmp_path / "agents" / "finder.md"
    finder.write_text("# user edited\n", encoding="utf-8")
    ensure_factory(tmp_path)
    assert finder.read_text(encoding="utf-8") == "# user edited\n"


def test_save_load_delete_agent(tmp_path: Path):
    ensure_factory(tmp_path)
    spec = load_agent(tmp_path, "finder")
    spec.name = "我的找片"
    spec.prompt = "只推一部。"
    save_agent(tmp_path, spec)
    loaded = load_agent(tmp_path, "finder")
    assert loaded.name == "我的找片"
    assert "只推一部" in loaded.prompt
    delete_agent(tmp_path, "finder")
    assert load_agent(tmp_path, "finder") is None
