"""Markdown agents / skills under ~/.config/moviedb (file-as-config)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ALLOWED_MODELS = ("grok-build", "grok-4.6", "grok-4.5", "grok-4")
DEFAULT_MODEL = "grok-build"
ID_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$")

# Closed catalog names. Write tools exist so allow_write can filter them.
READ_TOOLS = (
    "search",
    "works",
    "movie_get",
    "movie_reviews",
    "movie_magnets",
    "actor_get",
    "tag_search",
    "rank_movies",
    "top_list",
    "favorites_index",
    "queue_list",
    "show_cards",
    "skill_list",
    "skill_read",
    "memory_read",
    "memory_append",
)
WRITE_TOOLS = frozenset({"queue_add", "actor_collect"})
CATALOG_TOOLS = frozenset(READ_TOOLS) | WRITE_TOOLS

FINDER_PROMPT = """你是 moviedb 找片助手。先用 `uv run moviedb` 定位演员/番号，再用 works/标签或关键词收窄，必要时拉详情和评论再下判断。结论先番号，再一句话理由。不要编造番号。
"""

FINDER_MD = """---
id: finder
name: 找片
model: grok-build
max_steps: 16
web_search: true
allow_write: false
tools: []
skills:
  - brutal-pick
---

""" + FINDER_PROMPT

BRUTAL_SKILL_MD = """---
name: brutal-pick
description: 判断「被干得最惨」。触发：最惨、轮奸、凌辱、肉便器、铁牢。
---

步骤：search/works 收凌辱·轮奸·拘束·肉便器；排除精选集；
movie_get + movie_reviews 对照评论量与「惨」的描述；只推一部主推。
"""


@dataclass
class AgentSpec:
    id: str
    name: str
    model: str = DEFAULT_MODEL
    max_steps: int = 8
    web_search: bool = False
    allow_write: bool = False
    tools: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    prompt: str = ""
    dropped_tools: list[str] = field(default_factory=list)
    raw: str = ""
    path: Path | None = None


def default_home() -> Path:
    override = os.environ.get("MOVIEDB_HOME")
    if override:
        return Path(override)
    return Path.home() / ".config" / "moviedb"


def _valid_id(value: str) -> bool:
    return bool(ID_RE.fullmatch(value or "")) and 2 <= len(value) <= 40


def _as_bool(v: Any, default: bool = False) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in {"1", "true", "yes", "on"}
    if v is None:
        return default
    return bool(v)


def _as_int(v: Any, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def parse_simple_yaml(text: str) -> dict[str, Any]:
    """Tiny YAML subset: scalars + dash lists. Enough for agent/skill frontmatter."""
    out: dict[str, Any] = {}
    current_list: str | None = None
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if re.match(r"^\s+-\s+", raw) and current_list:
            item = raw.split("-", 1)[1].strip()
            if item.startswith(("'", '"')) and item.endswith(item[0]) and len(item) >= 2:
                item = item[1:-1]
            out.setdefault(current_list, []).append(item)
            continue
        m = re.match(r"^([A-Za-z0-9_]+)\s*:\s*(.*)$", raw)
        if not m:
            current_list = None
            continue
        key, val = m.group(1), m.group(2).strip()
        if val == "":
            current_list = key
            out[key] = []
            continue
        current_list = None
        if val.startswith(("'", '"')) and val.endswith(val[0]) and len(val) >= 2:
            out[key] = val[1:-1]
        elif val.lower() in {"true", "false"}:
            out[key] = val.lower() == "true"
        else:
            try:
                out[key] = int(val)
            except ValueError:
                out[key] = val
    return out


def split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    s = text.lstrip("\ufeff")
    if not s.startswith("---"):
        return {}, s
    rest = s[3:]
    if rest.startswith("\n"):
        rest = rest[1:]
    end = rest.find("\n---")
    if end < 0:
        return {}, text
    fm = rest[:end]
    body = rest[end + 4 :]
    if body.startswith("\n"):
        body = body[1:]
    return parse_simple_yaml(fm), body


def _filter_tools(
    names: list[str], *, allow_write: bool
) -> tuple[list[str], list[str]]:
    kept: list[str] = []
    dropped: list[str] = []
    seen: set[str] = set()
    for n in names:
        n = str(n).strip()
        if not n or n in seen:
            continue
        seen.add(n)
        if n not in CATALOG_TOOLS:
            dropped.append(n)
            continue
        if n in WRITE_TOOLS and not allow_write:
            dropped.append(n)
            continue
        kept.append(n)
    return kept, dropped


def parse_agent_md(text: str, *, stem: str | None = None) -> AgentSpec:
    meta, body = split_frontmatter(text)
    aid = str(meta.get("id") or stem or "").strip()
    if not _valid_id(aid):
        raise ValueError(f"invalid agent id {aid!r}")
    if stem and aid != stem:
        raise ValueError(f"agent id {aid!r} != filename stem {stem!r}")
    model = str(meta.get("model") or DEFAULT_MODEL).strip()
    if model not in ALLOWED_MODELS:
        model = DEFAULT_MODEL
    max_steps = _as_int(meta.get("max_steps"), 8)
    max_steps = min(16, max(1, max_steps))
    allow_write = _as_bool(meta.get("allow_write"), False)
    raw_tools = meta.get("tools") or []
    if not isinstance(raw_tools, list):
        raw_tools = []
    tools, dropped = _filter_tools([str(x) for x in raw_tools], allow_write=allow_write)
    raw_skills = meta.get("skills") or []
    if not isinstance(raw_skills, list):
        raw_skills = []
    skills = [str(x).strip() for x in raw_skills if str(x).strip()]
    name = str(meta.get("name") or aid).strip() or aid
    return AgentSpec(
        id=aid,
        name=name,
        model=model,
        max_steps=max_steps,
        web_search=_as_bool(meta.get("web_search"), False),
        allow_write=allow_write,
        tools=tools,
        skills=skills,
        prompt=body.strip() + ("\n" if body.strip() else ""),
        dropped_tools=dropped,
        raw=text,
    )


def dump_agent_md(spec: AgentSpec) -> str:
    lines = [
        "---",
        f"id: {spec.id}",
        f"name: {spec.name}",
        f"model: {spec.model}",
        f"max_steps: {spec.max_steps}",
        f"web_search: {'true' if spec.web_search else 'false'}",
        f"allow_write: {'true' if spec.allow_write else 'false'}",
        "tools:",
    ]
    for t in spec.tools:
        lines.append(f"  - {t}")
    lines.append("skills:")
    for s in spec.skills:
        lines.append(f"  - {s}")
    lines.append("---")
    lines.append("")
    prompt = spec.prompt.rstrip()
    if prompt:
        lines.append(prompt)
        lines.append("")
    return "\n".join(lines)


def agents_dir(home: Path) -> Path:
    return home / "agents"


def skills_dir(home: Path) -> Path:
    return home / "skills"


def memory_dir(home: Path) -> Path:
    return home / "memory"


def ensure_factory(home: Path) -> None:
    ad = agents_dir(home)
    sd = skills_dir(home) / "brutal-pick"
    ad.mkdir(parents=True, exist_ok=True)
    sd.mkdir(parents=True, exist_ok=True)
    memory_dir(home).mkdir(parents=True, exist_ok=True)
    finder = ad / "finder.md"
    if not finder.exists():
        finder.write_text(FINDER_MD, encoding="utf-8")
        os.chmod(finder, 0o600)
    skill = sd / "SKILL.md"
    if not skill.exists():
        skill.write_text(BRUTAL_SKILL_MD, encoding="utf-8")
        os.chmod(skill, 0o600)


def list_agents(home: Path) -> list[AgentSpec]:
    ensure_factory(home)
    out: list[AgentSpec] = []
    for p in sorted(agents_dir(home).glob("*.md")):
        try:
            spec = parse_agent_md(p.read_text(encoding="utf-8"), stem=p.stem)
        except ValueError:
            continue
        spec.path = p
        out.append(spec)
    return out


def load_agent(home: Path, agent_id: str) -> AgentSpec | None:
    p = agents_dir(home) / f"{agent_id}.md"
    if not p.is_file():
        return None
    spec = parse_agent_md(p.read_text(encoding="utf-8"), stem=p.stem)
    spec.path = p
    return spec


def save_agent(home: Path, spec: AgentSpec) -> Path:
    if not _valid_id(spec.id):
        raise ValueError(f"invalid agent id {spec.id!r}")
    ad = agents_dir(home)
    ad.mkdir(parents=True, exist_ok=True)
    # re-filter on save
    spec.tools, spec.dropped_tools = _filter_tools(
        spec.tools, allow_write=spec.allow_write
    )
    p = ad / f"{spec.id}.md"
    text = dump_agent_md(spec)
    p.write_text(text, encoding="utf-8")
    os.chmod(p, 0o600)
    spec.path = p
    spec.raw = text
    return p


def delete_agent(home: Path, agent_id: str) -> bool:
    p = agents_dir(home) / f"{agent_id}.md"
    if not p.is_file():
        return False
    p.unlink()
    return True


def list_skills(home: Path) -> list[dict[str, str]]:
    ensure_factory(home)
    out: list[dict[str, str]] = []
    root = skills_dir(home)
    if not root.is_dir():
        return out
    for p in sorted(root.glob("*/SKILL.md")):
        meta, _body = split_frontmatter(p.read_text(encoding="utf-8"))
        name = str(meta.get("name") or p.parent.name)
        desc = str(meta.get("description") or "")
        out.append({"name": name, "description": desc})
    return out


def load_skill(home: Path, name: str) -> dict[str, str]:
    p = skills_dir(home) / name / "SKILL.md"
    if not p.is_file():
        raise FileNotFoundError(name)
    meta, body = split_frontmatter(p.read_text(encoding="utf-8"))
    return {
        "name": str(meta.get("name") or name),
        "description": str(meta.get("description") or ""),
        "body": body.strip(),
    }


def load_memory(home: Path, agent_id: str) -> str:
    p = memory_dir(home) / f"{agent_id}.md"
    if not p.is_file():
        return ""
    return p.read_text(encoding="utf-8")


def save_memory(home: Path, agent_id: str, text: str) -> Path:
    d = memory_dir(home)
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{agent_id}.md"
    p.write_text(text, encoding="utf-8")
    os.chmod(p, 0o600)
    return p


def spec_public(spec: AgentSpec) -> dict[str, Any]:
    return {
        "id": spec.id,
        "name": spec.name,
        "model": spec.model,
        "max_steps": spec.max_steps,
        "web_search": spec.web_search,
        "allow_write": spec.allow_write,
        "tools": list(spec.tools),
        "skills": list(spec.skills),
        "prompt": spec.prompt,
        "dropped_tools": list(spec.dropped_tools),
        "raw": spec.raw or dump_agent_md(spec),
    }
