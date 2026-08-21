"""Web agent runtime: spawn local Grok Build (`grok -p`), no XAI_API_KEY."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx  # type: ignore

from moviedb.agent_files import AgentSpec, DEFAULT_MODEL, load_memory, load_skill

CARDS_FENCE_RE = re.compile(r"```cards\s*(\{.*?\})\s*```", re.S)
NUMBER_RE = re.compile(r"\b([A-Z]{2,10}-\d{2,6})\b")
CARDS_RULE = """
用当前仓库 `uv run moviedb` 查片，不要编造番号。禁止跑 `--help`。
定位演员后，一条 shell 里并行 works 标签（凌辱/輪姦/拘束/肉便器），不要一标签一次调用。
候选不超过 4 部再 movie get + reviews。先结论（一部主推番号 + 一句理由），再最多两个备选。
回复末尾单独输出 cards（主推在前，带一句理由）：
```cards
{"kind":"movies","items":[{"number":"IPX-374","title":"片名","reason":"一句话"}]}
```
"""


def default_project_cwd() -> Path:
    return Path(__file__).resolve().parents[2]


def grok_home() -> Path:
    return Path(os.environ.get("GROK_HOME") or (Path.home() / ".grok"))


# ---------------------------------------------------------------------------
# DSH (DeepSeek Harness) agent backend. Drives a real DSH agent
# (`dsh --profile moviedb-headless "<task>"`) that runs the moviedb CLI via its
# own bash tool, and maps its live session NDJSON stream onto the same SSE
# contract (text/tool/cards/done/error) as the Grok backend. No Grok needed.
# ---------------------------------------------------------------------------

DSH_PROFILE = "moviedb-headless"


def dsh_home() -> Path:
    return Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))


def find_dsh(explicit: str | None = None) -> str | None:
    if explicit == "":
        return None
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("DSH_BIN")
    if env:
        candidates.append(env)
    which = shutil.which("dsh")
    if which:
        candidates.append(which)
    seen: set[str] = set()
    for c in candidates:
        if c in seen:
            continue
        seen.add(c)
        p = Path(c)
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None


def dsh_status(
    dsh_bin: str | None = None, profile: str = DSH_PROFILE
) -> dict[str, Any]:
    """Check the dsh binary and that the moviedb-headless profile exists."""
    binary = find_dsh(dsh_bin)
    manifest = dsh_home() / "profiles" / profile / "package.json"
    ok = bool(binary) and manifest.is_file()
    return {"bin": binary, "profile": str(manifest.parent), "ok": ok}


def _dsh_tool_label(data: dict[str, Any]) -> str:
    """Best-effort human label for a DSH tool/call record (bash + args json)."""
    name = str(data.get("name") or "bash")
    args = data.get("arguments") or ""
    cmd = ""
    if isinstance(args, str):
        try:
            parsed = json.loads(args)
        except json.JSONDecodeError:
            parsed = {}
        if isinstance(parsed, dict):
            cmd = str(parsed.get("command") or parsed.get("cmd") or "")
    if name != "bash":
        return name
    return humanize_tool_event({"toolName": "bash", "rawInput": {"command": cmd or ""}})["name"]


def dsh_ndjson_stream(
    *,
    task: str,
    cwd: str,
    dsh_bin: str,
    profile: str = DSH_PROFILE,
    max_sec: int = 120,
) -> Iterator[dict[str, Any]]:
    """Spawn `dsh --profile <profile> <task>` and yield each NDJSON record.

    stdout is a stream of `{"seq","type","time","data"}` session events plus a
    final `{"relay":"end",...}` sentinel. Non-zero exit yields an error record.
    """
    cmd = [dsh_bin, "--profile", profile, task]
    env = dict(os.environ)
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=cwd,
        env=env,
    )
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                yield obj
        proc.wait(timeout=max_sec)
        if proc.returncode not in (0, None):
            err = ""
            if proc.stderr:
                err = proc.stderr.read()[:400]
            yield {
                "type": "error",
                "message": err.strip() or f"dsh exit {proc.returncode}",
            }
    finally:
        if proc.poll() is None:
            proc.kill()


def run_agent_dsh(
    *,
    spec: AgentSpec,
    message: str,
    home: Path,
    client: Any = None,
    dsh_bin: str | None = None,
    project_cwd: Path | str | None = None,
    session: str | None = None,
    profile: str = DSH_PROFILE,
    streamer: Callable[..., Iterator[dict[str, Any]]] | None = None,
) -> Iterator[dict[str, Any]]:
    """Drive a real DSH agent that runs the moviedb CLI; emit SSE events.

    Emits the same SSE events as `run_agent` (text / tool / cards / done / error)
    so the web UI and frontend are unchanged. The DSH agent decides its own
    multi-step tool use; cards are recovered from the final text fence.
    `streamer` is injectable for tests (defaults to spawning `dsh`).
    """
    st = dsh_status(dsh_bin, profile=profile)
    if not st["ok"] and streamer is None:
        yield {
            "type": "error",
            "data": {
                "code": "dsh_unavailable",
                "message": (
                    "本机找不到 dsh，或尚未初始化 moviedb-headless profile。"
                    "网页 Agent 改用 DSH（DeepSeek Harness）引擎，不再需要 Grok。"
                ),
            },
        }
        return

    cwd = str(project_cwd or default_project_cwd())
    system = build_system(spec, home)
    task = f"{system}\n\n用户请求：{message}"

    acc: list[str] = []
    sid = session
    model = spec.model or DEFAULT_MODEL
    yield {"type": "tool", "data": {"name": "dsh", "ok": True, "summary": "开始"}}
    if streamer is not None:
        gen = streamer(task=task, cwd=cwd, profile=profile)
    else:
        gen = dsh_ndjson_stream(
            task=task, cwd=cwd, dsh_bin=str(st["bin"]), profile=profile
        )
    for ev in gen:
        typ = ev.get("type")
        relay_end = ev.get("relay") == "end" and "type" not in ev
        if typ == "assistant/chunk":
            chunk = (ev.get("data") or {}).get("chunk") or {}
            if not isinstance(chunk, dict):
                continue
            if chunk.get("type") == "text-delta":
                piece = str(chunk.get("text") or "")
                acc.append(piece)
                yield {"type": "text", "data": {"delta": strip_cards_fence(piece)}}
        elif typ == "tool/call":
            yield {
                "type": "tool",
                "data": {"name": _dsh_tool_label(ev.get("data") or {}), "ok": True, "summary": ""},
            }
        elif typ == "request/header":
            cfg = ((ev.get("data") or {}).get("header") or {}).get("config") or {}
            if isinstance(cfg, dict) and cfg.get("model"):
                model = str(cfg["model"])
        elif typ == "error":
            yield {
                "type": "error",
                "data": {
                    "code": "remote",
                    "message": str(ev.get("message") or ev.get("data") or "dsh error")[:400],
                },
            }
            return
        elif relay_end or typ == "relay:end":
            if ev.get("reason") == "error":
                yield {
                    "type": "error",
                    "data": {
                        "code": "remote",
                        "message": "DSH agent 运行失败",
                    },
                }
                return
            sid = ev.get("session") or sid

    text = "".join(acc)
    cards = hydrate_cards(extract_cards(text), client)
    if cards:
        yield {"type": "cards", "data": cards}
    yield {"type": "done", "data": {"session": sid, "steps": 1, "model": model}}


def find_grok(explicit: str | None = None) -> str | None:
    if explicit == "":
        return None
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("GROK_BIN")
    if env:
        candidates.append(env)
    which = shutil.which("grok")
    if which:
        candidates.append(which)
    candidates.append(str(Path.home() / ".local" / "bin" / "grok"))
    seen: set[str] = set()
    for c in candidates:
        if c in seen:
            continue
        seen.add(c)
        p = Path(c)
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None


def _cmd_of(ev: dict[str, Any]) -> str:
    raw = ev.get("rawInput") or ev.get("input") or {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return raw
    if not isinstance(raw, dict):
        return ""
    return str(raw.get("command") or raw.get("cmd") or "")


def humanize_tool_event(ev: dict[str, Any]) -> dict[str, Any]:
    cmd = _cmd_of(ev)
    low = cmd.lower()
    label = "检索"
    if "search" in low and "actor" in low:
        label = "搜演员"
    elif "search" in low:
        label = "搜影片"
    elif "works" in low:
        label = "收片单"
    elif "reviews" in low:
        label = "读评论"
    elif "movie get" in low or "movie_get" in low:
        label = "读详情"
    elif ev.get("toolName") in {"read_file", "read"}:
        label = "读流程"
    elif (ev.get("toolName") or ev.get("title") or "") == "grok":
        label = "grok"
    return {"name": label, "ok": True, "summary": ev.get("status") or ""}


def resolve_grok_model(name: str | None) -> str | None:
    """CLI `-m` only accepts catalog ids. `grok-build` is the product, not an id."""
    n = (name or "").strip()
    if n in {"grok-4.6", "grok-4.5"}:
        return n
    return None


def grok_status(grok_bin: str | None = None) -> dict[str, Any]:
    binary = find_grok(grok_bin)
    auth = (grok_home() / "auth.json").is_file()
    return {"bin": binary, "auth": auth, "ok": bool(binary and auth)}


def _numbers_in(text: str, cap: int = 4) -> list[str]:
    nums: list[str] = []
    seen: set[str] = set()
    for n in NUMBER_RE.findall(text or ""):
        if n in seen:
            continue
        seen.add(n)
        nums.append(n)
        if len(nums) >= cap:
            break
    return nums


def extract_cards(text: str) -> dict[str, Any] | None:
    m = CARDS_FENCE_RE.search(text or "")
    if m:
        try:
            data = json.loads(m.group(1))
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict) and data.get("items"):
            return data
        nums = _numbers_in(m.group(1), 4)
        if nums:
            return {"kind": "movies", "items": [{"number": n} for n in nums]}
        return None
    nums = _numbers_in(text or "", 4)
    if not nums:
        return None
    return {"kind": "movies", "items": [{"number": n} for n in nums]}


def strip_cards_fence(text: str) -> str:
    return CARDS_FENCE_RE.sub("", text or "").strip()


def _movie_payload(result: Any) -> dict[str, Any] | None:
    data = getattr(result, "data", None) if result is not None else None
    if not isinstance(data, dict):
        return None
    movie = data.get("movie")
    return movie if isinstance(movie, dict) else None


def hydrate_cards(cards: dict[str, Any] | None, client: Any = None) -> dict[str, Any] | None:
    """Fill cover / score / date so the web wall can show stills, not just numbers."""
    if not cards or not isinstance(cards, dict):
        return cards
    items = cards.get("items")
    if not isinstance(items, list) or not items:
        return cards
    kind = str(cards.get("kind") or "movies")
    if client is None or kind != "movies":
        return cards

    from moviedb.contract import slim_movie
    from moviedb.services import movie_get

    out: list[dict[str, Any]] = []
    for it in items[:8]:
        if not isinstance(it, dict):
            continue
        ref = str(it.get("number") or it.get("id") or "").strip()
        if not ref:
            out.append(it)
            continue
        try:
            movie = _movie_payload(movie_get(client, ref))
        except Exception:
            movie = None
        if not movie:
            out.append(it)
            continue
        merged = slim_movie(movie)
        for key in ("title", "reason", "why", "note", "number", "id"):
            val = it.get(key)
            if val not in (None, ""):
                merged[key] = val
        if movie.get("cover_url"):
            merged["cover_url"] = movie["cover_url"]
        if movie.get("thumb_url"):
            merged["thumb_url"] = movie["thumb_url"]
        if movie.get("score") and not merged.get("score"):
            merged["score"] = movie.get("score")
        summary = str(movie.get("summary") or "")
        if summary and not merged.get("summary"):
            merged["summary"] = summary[:240]
        out.append(merged)
    return {"kind": kind, "items": out}


def events_to_sse(events: list[dict[str, Any]] | Iterator[dict[str, Any]]) -> str:
    chunks: list[str] = []
    for e in events:
        chunks.append(f"event: {e['type']}\n")
        chunks.append("data: " + json.dumps(e.get("data") or {}, ensure_ascii=False) + "\n\n")
    return "".join(chunks)


def build_system(spec: AgentSpec, home: Path, rules_tail: str | None = None) -> str:
    parts = [spec.prompt.strip()]
    for name in spec.skills:
        try:
            sk = load_skill(home, name)
        except FileNotFoundError:
            continue
        parts.append(f"## skill:{sk['name']}\n{sk.get('description') or ''}\n{sk.get('body') or ''}")
    mem = load_memory(home, spec.id).strip()
    if mem:
        parts.append("## memory\n" + mem[:8000])
    tail = CARDS_RULE.strip() if rules_tail is None else rules_tail
    if tail:
        parts.append(tail)
    return "\n\n".join(p for p in parts if p).strip() + "\n"


def grok_stream(
    *,
    prompt: str,
    cwd: str,
    grok_bin: str,
    model: str = "grok-build",
    session: str | None = None,
    rules: str | None = None,
    max_turns: int = 16,
    web_search: bool = True,
) -> Iterator[dict[str, Any]]:
    cmd = [
        grok_bin,
        "-p",
        prompt,
        "--cwd",
        cwd,
        "--output-format",
        "streaming-json",
        "--always-approve",
        "--no-auto-update",
        "--no-plan",
        "--effort",
        "medium",
        "--max-turns",
        str(max(1, int(max_turns))),
    ]
    mid = resolve_grok_model(model)
    if mid:
        cmd.extend(["-m", mid])
    if session:
        cmd.extend(["--resume", str(session)])
    if rules:
        cmd.extend(["--rules", rules])
    if not web_search:
        cmd.append("--disable-web-search")
    env = {**os.environ, "GROK_DISABLE_AUTOUPDATER": "1"}
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                yield obj
        proc.wait(timeout=60)
        if proc.returncode not in (0, None):
            err = ""
            if proc.stderr:
                err = proc.stderr.read()[:400]
            yield {
                "type": "error",
                "message": err.strip() or f"grok exit {proc.returncode}",
            }
    finally:
        if proc.poll() is None:
            proc.kill()


GrokRunner = Callable[..., Iterator[dict[str, Any]]]


def run_agent(
    *,
    spec: AgentSpec,
    message: str,
    home: Path,
    runner: GrokRunner | None = None,
    grok_bin: str | None = None,
    project_cwd: Path | str | None = None,
    session: str | None = None,
    client: Any = None,
) -> Iterator[dict[str, Any]]:
    if runner is None:
        st = grok_status(grok_bin)
        if not st["ok"]:
            yield {
                "type": "error",
                "data": {
                    "code": "grok_unavailable",
                    "message": "本机找不到 grok，或尚未 grok login。网页 Agent 复用 Grok Build，不需要 XAI_API_KEY。",
                },
            }
            return
        cwd = str(project_cwd or default_project_cwd())
        rules = build_system(spec, home)
        runner = lambda **_k: grok_stream(
            prompt=message,
            cwd=cwd,
            grok_bin=str(st["bin"]),
            model=spec.model,
            session=session,
            rules=rules,
            max_turns=spec.max_steps,
            web_search=spec.web_search,
        )

    acc: list[str] = []
    sid = session
    yield {
        "type": "tool",
        "data": {"name": "grok", "ok": True, "summary": "开始"},
    }
    for ev in runner():
        typ = ev.get("type")
        if typ == "tool_call":
            yield {"type": "tool", "data": humanize_tool_event(ev)}
        elif typ == "text":
            piece = ev.get("data") or ""
            if isinstance(piece, dict):
                piece = piece.get("text") or piece.get("data") or ""
            piece = str(piece)
            acc.append(piece)
            yield {"type": "text", "data": {"delta": strip_cards_fence(piece)}}
        elif typ == "error":
            yield {
                "type": "error",
                "data": {
                    "code": "remote",
                    "message": str(ev.get("message") or ev.get("data") or "grok error")[:400],
                },
            }
            return
        elif typ == "end":
            sid = ev.get("sessionId") or sid
    text = "".join(acc)
    cards = hydrate_cards(extract_cards(text), client)
    if cards:
        yield {"type": "cards", "data": cards}
    yield {
        "type": "done",
        "data": {"session": sid, "steps": 1, "model": "grok-build"},
    }


# ---------------------------------------------------------------------------
# OpenAI-compatible backend (provider-neutral: DeepSeek / Cursor Composer proxy /
# any /chat/completions endpoint that supports `tools` + tool-call streaming).
# Uses the closed in-process tool catalog from agent_tools.run_tool — no shell.
# ---------------------------------------------------------------------------

OPENAI_TOOLS_RULE = (
    "使用提供的 function 工具查片，不要编造番号。先用 search/works/actor_get 定位实体，"
    "再用标签或关键词收窄，必要时 movie_get/movie_reviews 验证再下结论。"
    "回复末尾单独输出卡片（主推在前，带一句理由）：\n"
    '```cards\n{"kind":"movies","items":[{"number":"IPX-374","title":"片名","reason":"一句话"}]}\n```'
)


def _openai_http_stream(
    base_url: str, api_key: str, payload: dict[str, Any]
) -> Iterator[dict[str, Any]]:
    """Low-level SSE reader for {base}/chat/completions. Yields parsed data objs."""
    url = base_url.rstrip("/") + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    with httpx.stream("POST", url, headers=headers, json=payload, timeout=120.0) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            line = (line or "").strip()
            if not line or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                yield obj


def _openai_stream_once(
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    *,
    chunk_source: Callable[[dict[str, Any]], Iterator[dict[str, Any]]] | None = None,
) -> Iterator[dict[str, Any]]:
    """One streaming round to an OpenAI-compatible endpoint.

    Normalizes raw ChatCompletions chunks into a small event vocabulary:
      text / tool_call_delta / finish.
    `chunk_source` is injectable for tests (defaults to a real HTTP stream).
    """
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": True,
    }
    if tools:
        payload["tools"] = tools
    source = chunk_source or (lambda p: _openai_http_stream(base_url, api_key, p))
    for obj in source(payload):
        choices = obj.get("choices") or []
        choice = choices[0] if isinstance(choices, list) and choices else {}
        delta = choice.get("delta") or {}
        content = delta.get("content")
        if content:
            yield {"type": "text", "data": {"delta": content}}
        for tc in delta.get("tool_calls") or []:
            if isinstance(tc, dict):
                yield {"type": "tool_call_delta", "data": tc}
        fin = choice.get("finish_reason")
        if fin:
            yield {"type": "finish", "data": {"reason": fin}}


def run_agent_openai(
    *,
    spec: AgentSpec,
    message: str,
    home: Path,
    client: Any = None,
    base_url: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
    session: Any = None,
    stream_once: Callable[..., Iterator[dict[str, Any]]] | None = None,
) -> Iterator[dict[str, Any]]:
    """Function-calling agent loop over any OpenAI-compatible endpoint.

    Emits the same SSE events as `run_agent` (text / tool / cards / done / error)
    so the web UI and frontend are unchanged. Tools execute in-process via
    `agent_tools.run_tool` (closed catalog) — never shell.
    """
    from moviedb.agent_tools import ToolContext, run_tool, summarize_tool, xai_function_tools

    if stream_once is None:
        if not base_url or not api_key:
            yield {
                "type": "error",
                "data": {
                    "code": "auth_required",
                    "message": "未配置 OpenAI 兼容后端：需要 MOVIEDB_OPENAI_BASE_URL 与 MOVIEDB_OPENAI_API_KEY",
                },
            }
            return
        model = model or spec.model or DEFAULT_MODEL
        runner: Callable[..., Iterator[dict[str, Any]]] = lambda msgs, tools: _openai_stream_once(
            base_url, api_key, model, msgs, tools
        )
    else:
        model = model or spec.model or DEFAULT_MODEL
        runner = stream_once

    system = build_system(spec, home, rules_tail=OPENAI_TOOLS_RULE)
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    if isinstance(session, list) and session:
        messages.extend(session)
    messages.append({"role": "user", "content": message})

    tools_schema = xai_function_tools(spec.tools)
    ctx = ToolContext(client=client, home=home, agent_id=spec.id)
    acc: list[str] = []
    max_steps = spec.max_steps
    steps = 0

    while steps < max_steps:
        steps += 1
        tool_calls: dict[int, dict[str, Any]] = {}
        round_text: list[str] = []

        for ev in runner(messages, tools_schema):
            t = ev["type"]
            if t == "text":
                d = str(ev["data"]["delta"])
                round_text.append(d)
                acc.append(d)
                yield {"type": "text", "data": {"delta": strip_cards_fence(d)}}
            elif t == "tool_call_delta":
                tc = ev["data"]
                idx = int(tc.get("index") or 0)
                slot = tool_calls.setdefault(idx, {"id": None, "name": "", "arguments": ""})
                if tc.get("id"):
                    slot["id"] = tc["id"]
                fc = tc.get("function") or {}
                if fc.get("name"):
                    slot["name"] += str(fc["name"])
                if fc.get("arguments"):
                    slot["arguments"] += str(fc["arguments"])

        if not tool_calls:
            # No tool use this round → text reply is final; stop.
            break

        # Execute every tool call in this round.
        assistant_tc = []
        for idx in sorted(tool_calls):
            slot = tool_calls[idx]
            name = str(slot["name"] or "").strip()
            call_id = str(slot["id"] or f"call_{idx}")
            assistant_tc.append(
                {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": name or "unknown", "arguments": slot["arguments"] or "{}"},
                }
            )
        messages.append({"role": "assistant", "content": None, "tool_calls": assistant_tc})

        for slot in (tool_calls[i] for i in sorted(tool_calls)):
            name = str(slot["name"] or "").strip()
            call_id = str(slot["id"] or "call_0")
            try:
                args = json.loads(slot["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {}
            if not isinstance(args, dict):
                args = {}
            result = run_tool(name, args, ctx)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": json.dumps(result.to_dict(), ensure_ascii=False),
                }
            )
            yield {
                "type": "tool",
                "data": {"name": name, "ok": result.ok, "summary": summarize_tool(name, result)},
            }

    text = "".join(acc)
    cards = hydrate_cards(extract_cards(text), client)
    if cards:
        yield {"type": "cards", "data": cards}
    yield {
        "type": "done",
        "data": {"session": session, "steps": steps, "model": model},
    }
