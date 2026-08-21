from pathlib import Path

from fastapi.testclient import TestClient

from moviedb.webapp import create_app

TOKEN = "secret-test"


def _client(tmp_path: Path, monkeypatch) -> TestClient:
    app = create_app(ui_token=TOKEN, data_home=tmp_path, grok_bin="")
    return TestClient(app)


def test_agent_list_requires_token(tmp_path: Path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    r = c.get("/api/agent/list")
    assert r.status_code == 401


def test_agent_list_seeds_finder(tmp_path: Path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    r = c.get("/api/agent/list", headers={"X-UI-Token": TOKEN})
    assert r.status_code == 200
    ids = [a["id"] for a in r.json()["agents"]]
    assert "finder" in ids


def test_agent_catalog_and_get_put(tmp_path: Path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    h = {"X-UI-Token": TOKEN}
    cat = c.get("/api/agent/catalog", headers=h)
    assert cat.status_code == 200
    names = {t["name"] for t in cat.json()["tools"]}
    assert "search" in names
    assert "show_cards" in names

    got = c.get("/api/agent/finder", headers=h)
    assert got.status_code == 200
    body = got.json()
    assert body["id"] == "finder"
    body["name"] = "找片改"
    body["prompt"] = "只推一部。"
    saved = c.put("/api/agent/finder", headers=h, json=body)
    assert saved.status_code == 200
    again = c.get("/api/agent/finder", headers=h).json()
    assert again["name"] == "找片改"
    assert "只推一部" in again["prompt"]


def test_agent_chat_without_grok_is_unavailable(tmp_path: Path, monkeypatch):
    # Force the grok backend path regardless of whether dsh is installed, so
    # the "grok unavailable" fallback is exercised deterministically.
    monkeypatch.setenv("MOVIEDB_AGENT_BACKEND", "grok")
    c = _client(tmp_path, monkeypatch)
    r = c.post(
        "/api/agent/chat",
        headers={"X-UI-Token": TOKEN},
        json={"agent": "finder", "message": "hi"},
    )
    assert r.status_code == 200
    assert "grok_unavailable" in r.text


def test_agent_chat_dsh_unavailable(tmp_path: Path, monkeypatch):
    # dsh backend selected; simulate dsh missing so the runner reports it.
    monkeypatch.setenv("MOVIEDB_AGENT_BACKEND", "dsh")
    monkeypatch.setattr(
        "moviedb.agent_runtime.dsh_status",
        lambda dsh_bin=None, profile="moviedb-headless": {
            "bin": None,
            "profile": "",
            "ok": False,
        },
    )
    c = _client(tmp_path, monkeypatch)
    r = c.post(
        "/api/agent/chat",
        headers={"X-UI-Token": TOKEN},
        json={"agent": "finder", "message": "hi"},
    )
    assert r.status_code == 200
    assert "dsh_unavailable" in r.text


def test_health_reports_backend_flags(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MOVIEDB_AGENT_BACKEND", "grok")
    c = TestClient(create_app(ui_token=TOKEN, data_home=tmp_path, grok_bin=""))
    r = c.get("/api/health")
    body = r.json()
    assert body["grok"] is False
    assert "dsh" in body
    assert body["agent_backend"] == "grok"
