"""The server serves the UI from ui_dir and /data/*, /llms.txt from the (separate) data dir."""

from __future__ import annotations

import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from knowledge_portal.http.engine_cache import get_engine, invalidate_engine_cache
from knowledge_portal.http.handler import PortalRequestHandler


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    monkeypatch.setenv("PORTAL_ACCESS_LOG", "0")
    monkeypatch.delenv("PORTAL_ALLOWED_HOSTS", raising=False)
    ui = tmp_path / "ui"
    (ui / "views").mkdir(parents=True)
    (ui / "dashboard.html").write_text("<html>ui</html>", encoding="utf-8")
    (ui / "views" / "graph.html").write_text("<html>graph</html>", encoding="utf-8")
    (ui / "data").mkdir()
    (ui / "data" / "graph.json").write_text('{"nodes": ["WRONG-from-ui"]}', encoding="utf-8")
    project = tmp_path / "proj"
    portal = project / ".portal"
    data = portal / "data"
    data.mkdir(parents=True)
    monkeypatch.setattr(PortalRequestHandler, "template_dir", ui)
    monkeypatch.setattr(PortalRequestHandler, "data_dir", data)
    monkeypatch.setattr(PortalRequestHandler, "project_dir", project)
    invalidate_engine_cache()
    server = ThreadingHTTPServer(("127.0.0.1", 0), PortalRequestHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    port = server.server_address[1]

    def get(path):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            c.request("GET", path)
            r = c.getresponse()
            return r.status, r.read()
        finally:
            c.close()

    try:
        yield get, ui, portal, data
    finally:
        server.shutdown()
        server.server_close()
        invalidate_engine_cache()


def test_empty_state_returns_json_404_not_crash(srv):
    get, *_ = srv
    status, body = get("/data/graph.json")
    assert status == 404
    assert "knowledge-portal scan" in json.loads(body)["error"]
    assert get("/api/stats")[0] < 500  # empty data must not crash the API
    assert get("/llms.txt")[0] == 404
    assert get("/dashboard.html") == (200, b"<html>ui</html>")
    assert get("/data/graph_viz.js")[0] == 200  # optional JS wrappers keep their stub


def test_data_served_from_data_dir_not_from_ui_dir(srv):
    get, ui, portal, data = srv
    (data / "graph.json").write_text('{"nodes": []}', encoding="utf-8")
    assert get("/data/graph.json") == (200, b'{"nodes": []}')
    assert get("/views/graph.html")[1] == b"<html>graph</html>"


def test_llms_and_views_data_come_from_portal_dir(srv):
    get, ui, portal, data = srv
    (portal / "llms.txt").write_text("# llms", encoding="utf-8")
    assert get("/llms.txt") == (200, b"# llms")
    (portal / "views" / "data").mkdir(parents=True)
    (portal / "views" / "data" / "omni-search-index.json").write_text("[]", encoding="utf-8")
    assert get("/views/data/omni-search-index.json") == (200, b"[]")
    (portal / "views" / "floorplan.html").write_text("<html>fp</html>", encoding="utf-8")
    assert get("/views/floorplan.html")[1] == b"<html>fp</html>"  # generated views overlay the UI


def test_traversal_is_blocked_in_both_roots(srv):
    get, ui, portal, data = srv
    (data.parent.parent / "secret.txt").write_text("s", encoding="utf-8")
    for p in ("/data/../../secret.txt", "/data/%2e%2e/%2e%2e/secret.txt", "/views/data/..%2f..%2fsecret.txt"):
        status, body = get(p)
        assert status in (400, 404) and b"s" != body


def test_engine_cache_keys_on_data_dir(tmp_path):
    proj = tmp_path / "p"
    proj.mkdir()
    a, b = tmp_path / "a" / "data", tmp_path / "b" / "data"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    invalidate_engine_cache()
    ea, eb = get_engine(proj, a), get_engine(proj, b)
    assert ea is not eb and ea.data_dir == a.resolve() and eb.data_dir == b.resolve()
    assert get_engine(proj, a) is ea
    invalidate_engine_cache()
