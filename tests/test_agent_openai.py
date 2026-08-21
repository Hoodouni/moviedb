"""OpenAI-compatible function-calling backend for the web agent (no Grok).

Covers the provider-neutral loop in agent_runtime.run_agent_openai: multi-step
tool calling over the closed catalog, streaming text, and cards-to-wall — all
driven by an injectable `stream_once` so no real endpoint is ever hit.
"""

from pathlib import Path

from moviedb.agent_files import ensure_factory, load_agent
from moviedb.agent_runtime import run_agent_openai


def _finder(tmp_path: Path):
    ensure_factory(tmp_path)
    spec = load_agent(tmp_path, "finder")
    assert spec is not None
    spec.tools = ["show_cards"]
    return spec


def test_openai_loop_tool_then_cards(tmp_path: Path):
    spec = _finder(tmp_path)

    state = {"n": 0}

    def runner(messages, tools):
        assert tools, "function schemas must be declared"
        assert any(t["name"] == "show_cards" for t in tools)
        state["n"] += 1
        if state["n"] == 1:
            yield {"type": "text", "data": {"delta": "我查到了："}}
            yield {
                "type": "tool_call_delta",
                "data": {"index": 0, "id": "c1", "function": {"name": "show_cards", "arguments": ""}},
            }
            yield {
                "type": "tool_call_delta",
                "data": {
                    "index": 0,
                    "function": {
                        "arguments": '{"kind":"movies","items":[{"number":"IPX-374","title":"铁牢"}]}'
                    },
                },
            }
            yield {"type": "finish", "data": {"reason": "tool_calls"}}
        else:
            yield {
                "type": "text",
                "data": {
                    "delta": '**IPX-374** 铁牢。\n```cards\n{"kind":"movies","items":[{"number":"IPX-374","title":"铁牢"}]}\n```'
                },
            }
            yield {"type": "finish", "data": {"reason": "stop"}}

    events = list(
        run_agent_openai(spec=spec, message="最惨的一部？", home=tmp_path, stream_once=runner)
    )
    types = [e["type"] for e in events]
    assert types == ["text", "tool", "text", "cards", "done"]

    tool = events[1]["data"]
    assert tool["name"] == "show_cards"
    assert tool["ok"] is True

    cards = events[3]["data"]
    assert cards["items"][0]["number"] == "IPX-374"
    assert cards["kind"] == "movies"
    # cards fence was stripped from the streamed text
    assert "```cards" not in events[2]["data"]["delta"]

    assert events[4]["data"]["model"] == "grok-build"


def test_openai_respects_max_steps_and_pure_text(tmp_path: Path):
    spec = _finder(tmp_path)

    def runner(messages, tools):
        yield {"type": "text", "data": {"delta": "直接答："}}
        yield {"type": "finish", "data": {"reason": "stop"}}

    events = list(
        run_agent_openai(spec=spec, message="hi", home=tmp_path, stream_once=runner)
    )
    types = [e["type"] for e in events]
    assert types == ["text", "done"]  # no tool_calls → single round, done
    assert "直接答" in events[0]["data"]["delta"]


def test_openai_missing_config_yields_auth_required(tmp_path: Path):
    spec = _finder(tmp_path)
    events = list(
        run_agent_openai(spec=spec, message="hi", home=tmp_path, base_url="", api_key=None)
    )
    assert events[0]["type"] == "error"
    assert events[0]["data"]["code"] == "auth_required"


def test_webapp_chat_uses_openai_backend_when_configured(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from moviedb.webapp import create_app

    monkeypatch.setenv("MOVIEDB_OPENAI_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("MOVIEDB_OPENAI_API_KEY", "k")

    captured = {}

    def fake_run(**kwargs):
        captured["base_url"] = kwargs.get("base_url")
        captured["model"] = kwargs.get("model")
        yield {"type": "text", "data": {"delta": "ok"}}
        yield {"type": "done", "data": {"session": None, "steps": 1, "model": kwargs.get("model")}}

    monkeypatch.setattr("moviedb.agent_runtime.run_agent_openai", fake_run)

    app = create_app(ui_token="secret-test", data_home=tmp_path, grok_bin="")
    c = TestClient(app)
    r = c.post(
        "/api/agent/chat",
        headers={"X-UI-Token": "secret-test"},
        json={"agent": "finder", "message": "hi"},
    )
    assert r.status_code == 200
    assert captured["base_url"] == "https://example.invalid/v1"
    assert "event: text" in r.text and "event: done" in r.text


def test_webapp_health_reports_openai_backend(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from moviedb.webapp import create_app

    app = create_app(ui_token="secret-test", data_home=tmp_path, grok_bin="")
    c = TestClient(app)

    # Without config the active backend depends on what's installed (dsh
    # preferred, then openai env, then grok). Pin it explicitly here.
    monkeypatch.setenv("MOVIEDB_AGENT_BACKEND", "grok")
    assert c.get("/api/health").json()["agent_backend"] == "grok"

    monkeypatch.setenv("MOVIEDB_AGENT_BACKEND", "openai")
    assert c.get("/api/health").json()["agent_backend"] == "openai"
