from fastapi.testclient import TestClient

from moviedb.webapp import create_app


def test_index_has_top_and_fullscreen_hooks():
    app = create_app(ui_token="secret-test")
    client = TestClient(app)
    html = client.get("/").text
    assert 'data-go="today"' in html
    assert 'data-go="year"' in html
    assert 'data-go="mine"' in html
    assert 'data-tab="discover"' not in html
    assert 'data-tab="favorites"' not in html
    assert 'data-tab="top"' not in html
    assert 'data-tab="works"' not in html
    assert 'data-tab="queue"' not in html
    assert 'id="door"' in html
    assert "muse-door" in html
    assert 'id="ch-today"' in html
    assert 'id="ch-year"' in html
    assert 'id="ch-mine"' in html
    assert 'id="gridToday"' in html
    assert 'id="gridYear"' in html
    assert 'id="home"' in html
    assert 'id="browse"' in html
    assert 'id="topYears"' in html
    assert 'id="yearAll"' in html
    assert 'id="favBoard"' in html
    assert 'id="dExpand"' in html
    assert "function loadHome" in html
    assert "function scrollToChapter" in html
    assert "playSourcesFromNumber" in html
    assert "function loadPlaySources" in html
    assert 'id="agentOpen"' in html
    assert 'id="agentPanel"' in html
    assert "function sendAgent" in html
    assert "agent-dock" in html
    assert "function appendLive" in html
    assert 'id="agentPicks"' in html
    assert "function renderPicks" in html
    assert "function enrichPicks" in html
    assert "function paintAgentCards" in html
    assert "function mountStill" in html
    assert 'name: "今日"' in html
    assert 'name: "年度"' in html
    assert 'name: "收藏"' in html
    assert 'id="toastContainer"' in html
    assert "function showToast" in html
    assert "function handleRoute" in html
    assert "function setHash" in html
    assert 'id="searchSuggest"' in html
    assert "function updateSuggest" in html
    assert 'id="drawerHandle"' in html
    assert 'id="agentPrompts"' in html
    assert "function renderSkeletons" in html


def test_index_browse_has_infinite_scroll_feed():
    """Browse wall (search / works) must page past the first 40 via sentinel."""
    app = create_app(ui_token="secret-test")
    html = TestClient(app).get("/").text
    assert 'id="gridMore"' in html
    assert "function loadFeedPage" in html
    assert "function startFeed" in html
    assert "watchFeed" in html
    assert 'page: "1", limit: "40"' not in html
    assert 'limit: "40",\n    page: "1"' not in html


def test_health_and_index():
    app = create_app(ui_token="secret-test")
    client = TestClient(app)
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True
    r = client.get("/")
    assert r.status_code == 200
    assert "moviedb" in r.text.lower() or "reel" in r.text.lower()


def test_api_requires_token():
    app = create_app(ui_token="secret-test")
    client = TestClient(app)
    r = client.get("/api/search", params={"q": "SSIS"})
    assert r.status_code == 401
    r = client.get(
        "/api/search",
        params={"q": "SSIS"},
        headers={"X-UI-Token": "secret-test"},
    )
    # may 400 from upstream mockless — but not 401
    assert r.status_code != 401


def test_img_rejects_unknown_host():
    app = create_app(ui_token="secret-test")
    client = TestClient(app)
    # no token needed for /api/img (browser <img> cannot send headers)
    r = client.get(
        "/api/img",
        params={"u": "https://evil.example/x.jpg"},
    )
    assert r.status_code == 400


def test_img_open_without_token_for_allowlisted_path_shape():
    app = create_app(ui_token="secret-test")
    client = TestClient(app)
    r = client.get("/api/img", params={"u": "https://tp.spfcas.com/x.jpg"})
    # may 502 on fetch, but must not be 401
    assert r.status_code != 401
