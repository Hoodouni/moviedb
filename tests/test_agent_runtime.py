from pathlib import Path

from moviedb.agent_files import ensure_factory, load_agent
from moviedb.agent_runtime import (
    extract_cards,
    events_to_sse,
    grok_status,
    humanize_tool_event,
    hydrate_cards,
    resolve_grok_model,
    run_agent,
    run_agent_dsh,
    strip_cards_fence,
)
from moviedb.contract import ok_result


def test_humanize_tool_event_from_cli_command():
    ev = {
        "toolName": "run_terminal_command",
        "rawInput": {"command": 'uv run moviedb search "明里" --type actor --json'},
    }
    assert humanize_tool_event(ev)["name"] == "搜演员"
    ev["rawInput"]["command"] = "uv run moviedb works -a M4Q7 -t 凌辱 --json"
    assert humanize_tool_event(ev)["name"] == "收片单"
    ev["rawInput"]["command"] = "uv run moviedb movie reviews IPX-374 --json"
    assert humanize_tool_event(ev)["name"] == "读评论"


def test_resolve_grok_model_skips_unknown_grok_build():
    assert resolve_grok_model("grok-build") is None
    assert resolve_grok_model("grok-4.6") == "grok-4.6"
    assert resolve_grok_model("grok-4.5") == "grok-4.5"


def test_extract_cards_fence_and_numbers():
    text = '主推 **DASD-321**。\n```cards\n{"kind":"movies","items":[{"number":"DASD-321","title":"铁牢"}]}\n```'
    cards = extract_cards(text)
    assert cards["items"][0]["number"] == "DASD-321"
    assert "```cards" not in strip_cards_fence(text)
    loose = extract_cards("可以看 KAWD-701 和 SSNI-201")
    assert [x["number"] for x in loose["items"]] == ["KAWD-701", "SSNI-201"]
    broken = extract_cards(
        "先看 IPX-177 再看 ATID-368。\n```cards\n{not-json IPX-374}\n```"
    )
    assert [x["number"] for x in broken["items"]] == ["IPX-374"]


def test_runtime_maps_grok_stream(tmp_path: Path):
    ensure_factory(tmp_path)
    spec = load_agent(tmp_path, "finder")
    assert spec is not None

    def runner(**_kwargs):
        yield {"type": "tool_call", "toolName": "run_terminal_cmd", "status": "in_progress"}
        yield {
            "type": "text",
            "data": '**DASD-321** 铁牢最惨。\n```cards\n{"kind":"movies","items":[{"number":"DASD-321","title":"铁牢"}]}\n```',
        }
        yield {"type": "end", "sessionId": "sess-1", "stopReason": "end_turn"}

    events = list(
        run_agent(
            spec=spec,
            message="铃木春心被干最惨的是哪部",
            home=tmp_path,
            runner=runner,
        )
    )
    types = [e["type"] for e in events]
    assert types == ["tool", "tool", "text", "cards", "done"]
    assert events[0]["data"]["name"] == "grok"
    assert events[1]["data"]["name"] == "检索"
    assert "DASD-321" in events[2]["data"]["delta"]
    assert "```cards" not in events[2]["data"]["delta"]
    assert events[3]["data"]["items"][0]["number"] == "DASD-321"
    assert events[4]["data"]["session"] == "sess-1"


def test_events_to_sse_format():
    raw = events_to_sse(
        [{"type": "text", "data": {"delta": "hi"}}, {"type": "done", "data": {"steps": 1}}]
    )
    assert "event: text\n" in raw
    assert 'data: {"delta": "hi"}' in raw or 'data: {"delta":"hi"}' in raw
    assert "event: done\n" in raw


def test_missing_grok_is_unavailable(tmp_path: Path):
    ensure_factory(tmp_path)
    spec = load_agent(tmp_path, "finder")
    events = list(
        run_agent(
            spec=spec,
            message="hi",
            home=tmp_path,
            grok_bin="",
        )
    )
    assert events[0]["type"] == "error"
    assert events[0]["data"]["code"] == "grok_unavailable"


def test_grok_status_shape():
    st = grok_status(grok_bin="")
    assert st["ok"] is False
    assert st["bin"] is None


def test_missing_dsh_is_unavailable(tmp_path: Path):
    ensure_factory(tmp_path)
    spec = load_agent(tmp_path, "finder")
    events = list(
        run_agent_dsh(
            spec=spec,
            message="hi",
            home=tmp_path,
            dsh_bin="",
        )
    )
    assert events[0]["type"] == "error"
    assert events[0]["data"]["code"] == "dsh_unavailable"


def test_runtime_maps_dsh_stream(tmp_path: Path):
    ensure_factory(tmp_path)
    spec = load_agent(tmp_path, "finder")
    assert spec is not None

    def streamer(**_kwargs):
        yield {
            "seq": 1,
            "type": "turn/start",
            "data": {"turn": 1},
        }
        yield {
            "seq": 2,
            "type": "tool/call",
            "data": {
                "name": "bash",
                "arguments": '{"command":"./.venv/bin/moviedb search \'铃木\' --type actor --json"}',
            },
        }
        yield {
            "seq": 3,
            "type": "assistant/chunk",
            "data": {"chunk": {"type": "text-delta", "text": "**DASD-321** 铁牢最惨。"}},
        }
        yield {
            "seq": 4,
            "type": "assistant/chunk",
            "data": {
                "chunk": {
                    "type": "text-delta",
                    "text": '\n```cards\n{"kind":"movies","items":[{"number":"DASD-321","title":"铁牢"}]}\n```',
                }
            },
        }
        yield {
            "seq": 5,
            "type": "turn/end",
            "data": {"reason": {"kind": "completed"}},
        }
        yield {
            "relay": "end",
            "reason": "completed",
            "session": "session-dsh-1",
        }

    events = list(
        run_agent_dsh(
            spec=spec,
            message="铃木最惨那部",
            home=tmp_path,
            streamer=streamer,
        )
    )
    types = [e["type"] for e in events]
    assert types[0] == "tool"
    assert "text" in types
    assert "cards" in types
    assert types[-1] == "done"
    # tool event humanized from the bash command -> 搜演员
    assert events[1]["data"]["name"] == "搜演员"
    # text delta stripped of cards fence
    assert "```cards" not in (events[2]["data"]["delta"] + events[3]["data"]["delta"])
    cards = next(e for e in events if e["type"] == "cards")
    assert cards["data"]["items"][0]["number"] == "DASD-321"
    assert events[-1]["data"]["session"] == "session-dsh-1"


def test_dsh_error_stream(tmp_path: Path):
    ensure_factory(tmp_path)
    spec = load_agent(tmp_path, "finder")

    def streamer(**_kwargs):
        yield {
            "relay": "end",
            "reason": "error",
            "session": "s",
        }

    events = list(
        run_agent_dsh(spec=spec, message="q", home=tmp_path, streamer=streamer)
    )
    assert events[-1]["type"] == "error"
    assert events[-1]["data"]["code"] == "remote"



def test_hydrate_cards_without_client_passthrough():
    cards = {"kind": "movies", "items": [{"number": "IPX-633", "title": "大姨"}]}
    assert hydrate_cards(cards, None) is cards


def test_hydrate_cards_fills_cover(monkeypatch):
    def fake_get(_client, ref, **_kw):
        assert ref == "IPX-633"
        return ok_result(
            "movie.get",
            {
                "movie": {
                    "id": "8w7Da",
                    "number": "IPX-633",
                    "title": "接口标题",
                    "cover_url": "https://c/cover.jpg",
                    "thumb_url": "https://c/thumb.jpg",
                    "score": "4.63",
                    "release_date": "2021-03-13",
                    "summary": "简介一段",
                }
            },
        )

    monkeypatch.setattr("moviedb.services.movie_get", fake_get)
    out = hydrate_cards(
        {
            "kind": "movies",
            "items": [{"number": "IPX-633", "title": "自定义", "reason": "腿"}],
        },
        client=object(),
    )
    item = out["items"][0]
    assert item["cover_url"] == "https://c/cover.jpg"
    assert item["thumb_url"] == "https://c/thumb.jpg"
    assert item["title"] == "自定义"
    assert item["reason"] == "腿"
    assert item["score"] == "4.63"
    assert item["summary"] == "简介一段"


def test_runtime_hydrates_cards(tmp_path: Path, monkeypatch):
    ensure_factory(tmp_path)
    spec = load_agent(tmp_path, "finder")

    def fake_get(_client, ref, **_kw):
        return ok_result(
            "movie.get",
            {
                "movie": {
                    "id": "x",
                    "number": ref,
                    "title": "铁牢",
                    "cover_url": "https://c/x.jpg",
                    "score": "4.5",
                }
            },
        )

    monkeypatch.setattr("moviedb.services.movie_get", fake_get)

    def runner(**_kwargs):
        yield {
            "type": "text",
            "data": '**DASD-321** 铁牢。\n```cards\n{"kind":"movies","items":[{"number":"DASD-321","title":"铁牢"}]}\n```',
        }
        yield {"type": "end", "sessionId": "sess-2"}

    events = list(
        run_agent(
            spec=spec,
            message="q",
            home=tmp_path,
            runner=runner,
            client=object(),
        )
    )
    cards = next(e for e in events if e["type"] == "cards")
    assert cards["data"]["items"][0]["cover_url"] == "https://c/x.jpg"
    assert cards["data"]["items"][0]["score"] == "4.5"
