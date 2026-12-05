"""PORTAL_REQUIRE_AUTH, health probes and PORTAL_RATE_LIMIT behaviour over real HTTP."""

from __future__ import annotations

import json

import pytest

from knowledge_portal import __version__
from knowledge_portal.http import handler, ratelimit, routes_probe

TOKEN = "s3cret-token-value"


@pytest.fixture(autouse=True)
def _fresh_limiter(monkeypatch):
    monkeypatch.setattr(ratelimit, "_LIMITER_STATE", None)
    monkeypatch.delenv("PORTAL_REQUIRE_AUTH", raising=False)
    monkeypatch.delenv("PORTAL_RATE_LIMIT", raising=False)
    routes_probe._READY_CACHE.clear()
    monkeypatch.setitem(handler.PortalRequestHandler._rebuild_state, "phase", "idle")


def test_healthz_always_ok(portal):
    status, body = portal.get_json("/healthz")
    assert status == 200 and body == {"status": "ok", "version": __version__}


def test_readyz_reasons_then_ready(portal, monkeypatch):
    status, body = portal.get_json("/readyz")
    assert status == 503 and body["status"] == "not_ready" and "no_data" in body["reasons"]

    (portal.template / "data" / "graph.json").write_text("{not json", encoding="utf-8")
    status, body = portal.get_json("/readyz")
    assert status == 503 and "data_unreadable" in body["reasons"]

    (portal.template / "data" / "graph.json").write_text(json.dumps({"nodes": [], "edges": []}), encoding="utf-8")
    status, body = portal.get_json("/readyz")
    assert status == 200 and body["status"] == "ready" and "reasons" not in body

    monkeypatch.setitem(handler.PortalRequestHandler._rebuild_state, "phase", "error")
    status, body = portal.get_json("/readyz")
    assert status == 503 and body["reasons"] == ["rebuild_failed"]


def test_probes_respect_host_allowlist(portal):
    for path in ("/healthz", "/readyz"):
        status, _h, _d = portal.request("GET", path, headers={"Host": "evil.example"})
        assert status == 403


def test_default_mode_reads_stay_open_with_token_configured(portal, monkeypatch):
    monkeypatch.setenv("PORTAL_API_TOKEN", TOKEN)
    assert portal.get_json("/api/stats")[0] == 200


def test_require_auth_all_protects_reads_but_not_probes_or_static_ui(portal, monkeypatch):
    monkeypatch.setenv("PORTAL_API_TOKEN", TOKEN)
    monkeypatch.setenv("PORTAL_REQUIRE_AUTH", "all")
    (portal.template / "data" / "graph.json").write_text("{}", encoding="utf-8")
    (portal.template / "app.js").write_text("// ui", encoding="utf-8")
    (portal.template / "llms.txt").write_text("llms", encoding="utf-8")

    assert portal.get_json("/healthz")[0] == 200
    assert portal.get_json("/readyz")[0] in (200, 503)
    assert portal.request("GET", "/dashboard.html")[0] == 200
    assert portal.request("GET", "/")[0] == 200
    assert portal.request("GET", "/app.js")[0] == 200

    for path in ("/api/stats", "/api/file?path=src.py", "/data/graph.json", "/llms.txt", "/api/nope"):
        status, hdrs, _d = portal.request("GET", path)
        assert status == 401, path
        assert "www-authenticate" in hdrs
    assert portal.request("GET", "/api/stats", headers={"X-Portal-Token": "wrong"})[0] == 401

    assert portal.request("GET", "/api/stats", headers={"X-Portal-Token": TOKEN})[0] == 200
    assert portal.request("GET", "/api/stats", headers={"Authorization": f"Bearer {TOKEN}"})[0] == 200
    assert portal.request("GET", "/data/graph.json", headers={"X-Portal-Token": TOKEN})[0] == 200
    assert portal.request("GET", "/llms.txt", headers={"Authorization": f"Bearer {TOKEN}"})[0] == 200


def test_require_auth_all_without_configured_token_fails_closed(portal, monkeypatch):
    monkeypatch.delenv("PORTAL_API_TOKEN", raising=False)
    monkeypatch.setenv("PORTAL_REQUIRE_AUTH", "all")
    assert portal.get_json("/api/stats")[0] == 401
    assert portal.request("GET", "/api/stats", headers={"X-Portal-Token": ""})[0] == 401


def test_unknown_require_auth_value_fails_closed(portal, monkeypatch):
    monkeypatch.setenv("PORTAL_API_TOKEN", TOKEN)
    monkeypatch.setenv("PORTAL_REQUIRE_AUTH", "bogus")
    assert portal.get_json("/api/stats")[0] == 401


def test_rate_limit_returns_429_with_retry_after(portal, monkeypatch):
    monkeypatch.setenv("PORTAL_RATE_LIMIT", "3/min")
    codes = [portal.request("GET", "/api/search?q=x")[0] for _ in range(3)]
    assert 429 not in codes
    status, hdrs, data = portal.request("GET", "/api/search?q=x")
    assert status == 429
    assert int(hdrs["retry-after"]) >= 1
    assert json.loads(data)["error"] == "Too many requests"
    # cheap endpoints and probes are not limited
    for _ in range(10):
        assert portal.get_json("/healthz")[0] == 200
        assert portal.get_json("/api/stats")[0] == 200


def test_rate_limit_applies_to_post_and_can_be_disabled(portal, monkeypatch):
    monkeypatch.setenv("PORTAL_RATE_LIMIT", "2/min")
    monkeypatch.delenv("PORTAL_READ_ONLY", raising=False)
    codes = [portal.post_json("/api/slice-for-task", {"task": "x"})[0] for _ in range(4)]
    assert codes[-1] == 429 and codes[0] != 429

    monkeypatch.setenv("PORTAL_RATE_LIMIT", "0")
    assert all(portal.request("GET", "/api/search?q=x")[0] != 429 for _ in range(10))


def test_rate_limit_runs_after_auth(portal, monkeypatch):
    monkeypatch.setenv("PORTAL_API_TOKEN", TOKEN)
    monkeypatch.setenv("PORTAL_RATE_LIMIT", "1/min")
    for _ in range(3):  # unauthenticated POSTs are rejected with 401 and never consume tokens
        assert portal.post_json("/api/slice-for-task", {})[0] == 401
    assert portal.post_json("/api/slice-for-task", {}, headers={"X-Portal-Token": TOKEN})[0] != 429
