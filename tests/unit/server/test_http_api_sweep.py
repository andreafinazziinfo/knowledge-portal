"""Sweep every documented HTTP endpoint of an in-process portal serving a freshly scanned project."""

from __future__ import annotations

import http.client
import json
import shutil
import threading
from http.server import ThreadingHTTPServer

import pytest

from knowledge_portal.http.engine_cache import invalidate_engine_cache
from knowledge_portal.http.handler import PortalRequestHandler
from unit._helpers import REPO_ROOT

GET_PATHS = [
    "/api/stats", "/api/tree", "/api/telemetry", "/api/rebuild/status", "/api/live-status", "/api/meta/head",
    "/api/search?q=user", "/api/search?q=user&limit=2&detail=full", "/api/search?q=", "/api/arch-diff", "/api/endpoints",
    "/api/backlinks?path=docs/architecture.md", "/api/audit-report", "/api/audit-report?format=sarif",
    "/api/mission-pack?task=add+user", "/api/pr-context?base=main", "/api/test-oracle?files=app/models/user.py",
    "/api/data-contracts", "/api/runtime-modes", "/api/file?path=docs/architecture.md", "/api/file?path=../../etc/passwd",
    "/api/file?path=app/models/user.py", "/api/file?path=",
    "/api/neighbors?node_id=app/models/user.py", "/api/flows", "/api/flows?q=user", "/api/schema", "/api/schema?table=users",
    "/api/stack", "/api/context-pack?q=user&max_tokens=500", "/api/impact?target=app/models/user.py&depth=2",
    "/api/health-audit", "/api/call-graph?symbol=create_user", "/api/ownership", "/api/invariants", "/api/config-matrix",
    "/api/config-matrix?drift_only=1", "/api/iac-topology", "/api/ai-registry", "/api/compliance", "/api/compliance?framework=soc2",
    "/api/cve-report", "/api/dead-code", "/api/quality-telemetry", "/api/git-dag", "/api/adr-graph", "/api/adr-graph?domain=x",
    "/api/mission-control", "/api/module-cards", "/api/agent-instructions-audit", "/api/sarif-findings",
    "/api/vertical-slices", "/api/vertical-slices?layer=api&detail=compact", "/api/async-topology",
    "/api/async-topology?kind=celery", "/api/search?limit=notanumber", "/api/impact?depth=999&target=x",
    "/api/does-not-exist", "/dashboard.html", "/", "/data/graph.json", "/data/../../etc/passwd", "/%2e%2e/%2e%2e/etc/passwd",
]


@pytest.fixture(scope="module")
def live(scan_env, tmp_path_factory):
    root = tmp_path_factory.mktemp("http_sweep")
    template = root / "template"
    shutil.copytree(scan_env["data"], template / "data")
    (template / "dashboard.html").write_text("<html><body>dash</body></html>", encoding="utf-8")
    project = root / "project"
    shutil.copytree(scan_env["project"], project)
    saved = (PortalRequestHandler.template_dir, getattr(PortalRequestHandler, "project_dir", None))
    PortalRequestHandler.template_dir = template
    PortalRequestHandler.project_dir = project
    invalidate_engine_cache()
    import os

    os.environ["PORTAL_ACCESS_LOG"] = "0"
    server = ThreadingHTTPServer(("127.0.0.1", 0), PortalRequestHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()
    PortalRequestHandler.template_dir, PortalRequestHandler.project_dir = saved
    invalidate_engine_cache()


def _get(port, path, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        conn.request("GET", path, headers=headers or {})
        r = conn.getresponse()
        return r.status, dict((k.lower(), v) for k, v in r.getheaders()), r.read()
    finally:
        conn.close()


@pytest.mark.parametrize("path", GET_PATHS)
def test_get_never_5xx_and_json_is_valid(live, path):
    status, headers, body = _get(live, path)
    assert status < 500, (path, status, body[:200])
    if headers.get("content-type", "").startswith("application/json"):
        json.loads(body.decode("utf-8"))
    if "passwd" in path:
        assert b"root:" not in body


def test_core_endpoints_return_data(live):
    status, _, body = _get(live, "/api/stats")
    assert status == 200 and json.loads(body)["total_nodes"] >= 1
    status, _, body = _get(live, "/api/search?q=user")
    assert status == 200 and "user" in body.decode("utf-8").lower()
    status, _, body = _get(live, "/api/file?path=docs/architecture.md")
    assert status == 200
    status, _, body = _get(live, "/api/health-audit")
    assert status == 200 and "summary" in json.loads(body)
    status, headers, _ = _get(live, "/dashboard.html")
    assert status == 200 and "text/html" in headers["content-type"]


def test_security_headers_present(live):
    _, headers, _ = _get(live, "/dashboard.html")
    assert headers.get("x-content-type-options") == "nosniff"
    assert "content-security-policy" in headers


def test_host_header_rejected_for_foreign_host(live):
    status, _, _ = _get(live, "/api/stats", headers={"Host": "evil.example.org"})
    assert status in (400, 403, 421)


def _post(port, path, body, ctype="application/json"):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.request("POST", path, body=body, headers={"Content-Type": ctype})
        r = conn.getresponse()
        return r.status, r.read()
    finally:
        conn.close()


def test_post_body_validation(live):
    assert _post(live, "/api/slice-for-task", b"x" * (70 * 1024))[0] == 413
    assert _post(live, "/api/slice-for-task", b"{nope")[0] == 400
    assert _post(live, "/api/slice-for-task", b"[1]")[0] == 400
    assert _post(live, "/api/slice-for-task", b'{"task": "t"}', "text/plain")[0] == 415
    assert _post(live, "/api/nope", b"{}")[0] == 404
    assert _post(live, "/api/slice-for-task", b'{"files": "x"}')[0] == 400
    assert _post(live, "/api/check-diff", b'{"base": "--output=x"}')[0] == 400
    assert _post(live, "/api/check-diff", b'{"files": ["-x"]}')[0] == 400
    assert _post(live, "/api/handoff-pack", b'{"files": ["-x"]}')[0] == 400


def test_post_task_tools_ok(live):
    status, body = _post(live, "/api/slice-for-task", b'{"task": "user service", "max_tokens": 500}')
    assert status == 200 and isinstance(json.loads(body), dict)
    status, body = _post(live, "/api/handoff-pack", b'{"task": "user", "files": ["app/models/user.py"]}')
    assert status == 200
    status, body = _post(live, "/api/check-diff", b'{"files": ["app/models/user.py"], "base": "HEAD"}')
    assert status < 500


def test_codemode_over_http_disabled_by_default(live, monkeypatch):
    monkeypatch.delenv("PORTAL_ENABLE_CODEMODE", raising=False)
    assert _post(live, "/api/codemode", b'{"code": "result = 1"}')[0] == 403


def test_codemode_over_http_enabled(live, monkeypatch):
    monkeypatch.setenv("PORTAL_ENABLE_CODEMODE", "1")
    status, body = _post(live, "/api/codemode", b'{"code": "result = 1 + 1"}')
    assert status == 200 and json.loads(body)["result"]["result"] == 2
    assert _post(live, "/api/codemode", b'{"code": "result = ().__class__"}')[0] == 400
    assert _post(live, "/api/codemode", b'{"code": ""}')[0] == 400


def test_rebuild_accepted_then_status(live):
    import time

    status, body = _post(live, "/api/rebuild", b"{}")
    assert status in (200, 409)
    for _ in range(100):
        s, _, b = _get(live, "/api/rebuild/status")
        if not json.loads(b).get("rebuilding"):
            break
        time.sleep(0.1)
    assert s == 200


def test_repo_template_untouched():
    assert (REPO_ROOT / "template").exists()
