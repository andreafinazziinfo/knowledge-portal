"""Regression tests for the confirmed security proofs of concept."""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path

import pytest

from knowledge_portal.core.gitsafe import safe_git_paths, safe_git_ref
from knowledge_portal.mcp_server import PortalMcpEngine
from knowledge_portal.mcp.transport import handle_jsonrpc_request
from knowledge_portal.http.handler import PortalRequestHandler
from knowledge_portal.http.params import _qint, BadRequest
from knowledge_portal.http.security import PORTAL_CSP, resolve_startup_token, safe_resolve_under

BAD_REFS = ["--output=/tmp/x", "-h", "a b", "a\x00b", "a:b", "x\ny", "", "a..b", "-", "--end-of-options"]


# ---------------------------------------------------------------- git argument injection
def test_safe_git_ref_accepts_and_rejects():
    for ok in ("main", "HEAD", "HEAD~1", "origin/feature-x", "v1.2.3", "HEAD@{1}", "abc123^"):
        assert safe_git_ref(ok, "HEAD") == ok
    assert safe_git_ref("", "main") == "main"
    assert safe_git_ref(None, "main") == "main"
    for bad in ("--output=/tmp/x", "-h", "a b", "a\x00b", "a:b", "a\nb", "a..b", "x" * 300, 5):
        with pytest.raises(ValueError):
            safe_git_ref(bad, "HEAD")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        safe_git_paths(["ok.py", "--output=/tmp/x"])
    assert safe_git_paths(["a.py", " b.py "]) == ["a.py", "b.py"]


def test_pr_context_api_rejects_option_injection(portal, tmp_path):
    victim = tmp_path / "pwned"
    for base in (f"--output={victim}", "-h", "a b"):
        status, body = portal.get_json("/api/pr-context?base=" + urllib.parse.quote(base))
        assert status == 400, base
        assert body["ok"] is False
    assert not list(tmp_path.glob("pwned*"))
    status, body = portal.get_json("/api/pr-context?base=HEAD")
    assert status == 200


def test_check_diff_api_rejects_option_injection(portal, tmp_path):
    victim = tmp_path / "pwned2"
    status, body = portal.post_json("/api/check-diff", {"base": f"--output={victim}"})
    assert status == 400
    status, body = portal.post_json("/api/check-diff", {"base": "HEAD", "files": [f"--output={victim}"]})
    assert status == 400
    assert not list(tmp_path.glob("pwned2*"))
    status, _ = portal.post_json("/api/check-diff", {"base": "HEAD", "files": ["src.py"]})
    assert status == 200


def test_mcp_engine_rejects_option_injection(tmp_path):
    project = tmp_path / "p"
    (project / "data").mkdir(parents=True)
    (project / ".git").mkdir()
    victim = tmp_path / "pwned3"
    eng = PortalMcpEngine(project, project / "data")
    res = eng.pr_context(base=f"--output={victim}")
    assert res.get("error")
    res = eng.check_diff(files=["a.py"], base=f"--output={victim}")
    assert res.get("error")
    res = eng.check_diff(files=[f"--output={victim}"], base="HEAD")
    assert res.get("error")
    resp = handle_jsonrpc_request(eng, {
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "portal_pr_context", "arguments": {"base": f"--output={victim}"}},
    })
    assert resp is not None and resp["result"]["isError"] is True
    assert not list(tmp_path.glob("pwned3*"))
    assert not list(project.glob("pwned3*"))


# ---------------------------------------------------------------- CORS / host / content type
def test_no_cors_headers_by_default(portal):
    status, hdrs, _ = portal.request("GET", "/api/stats", headers={"Origin": "https://evil.example"})
    assert status == 200
    assert "access-control-allow-origin" not in hdrs
    status, hdrs, _ = portal.request("OPTIONS", "/api/stats", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in hdrs


def test_cors_only_for_allowlisted_origin(portal, monkeypatch):
    monkeypatch.setenv("PORTAL_CORS_ORIGINS", "https://good.example, https://other.example")
    _, hdrs, _ = portal.request("GET", "/api/stats", headers={"Origin": "https://good.example"})
    assert hdrs["access-control-allow-origin"] == "https://good.example"
    assert "Origin" in hdrs["vary"]
    _, hdrs, _ = portal.request("OPTIONS", "/api/stats", headers={"Origin": "https://good.example"})
    assert hdrs["access-control-allow-origin"] == "https://good.example"
    _, hdrs, _ = portal.request("GET", "/api/stats", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in hdrs
    assert "Origin" in hdrs["vary"]


def test_host_header_allowlist(portal, monkeypatch):
    for host in ("localhost", "localhost:8000", "127.0.0.1", f"127.0.0.1:{portal.port}", "[::1]:80"):
        status, _, _ = portal.request("GET", "/api/stats", headers={"Host": host})
        assert status == 200, host
    for method in ("GET", "OPTIONS"):
        status, _, _ = portal.request(method, "/api/stats", headers={"Host": "evil.example"})
        assert status == 403
    status, _, _ = portal.request("POST", "/api/check-diff", b"{}", {"Host": "evil.example", "Content-Type": "application/json"})
    assert status == 403
    status, _, _ = portal.request("GET", "/dashboard.html", headers={"Host": "evil.example:80"})
    assert status == 403
    monkeypatch.setenv("PORTAL_ALLOWED_HOSTS", "portal.internal")
    status, _, _ = portal.request("GET", "/api/stats", headers={"Host": "portal.internal:9000"})
    assert status == 200
    monkeypatch.setenv("PORTAL_ALLOWED_HOSTS", "*")
    status, _, _ = portal.request("GET", "/api/stats", headers={"Host": "anything.example"})
    assert status == 200


def test_post_requires_json_content_type(portal):
    for ctype in ("text/plain", "application/x-www-form-urlencoded", ""):
        headers = {"Content-Type": ctype} if ctype else {}
        status, _, _ = portal.request("POST", "/api/check-diff", b'{"base":"HEAD"}', headers)
        assert status == 415, ctype
    status, _, _ = portal.request("POST", "/api/check-diff", b'{"base":"HEAD"}', {"Content-Type": "application/json; charset=utf-8"})
    assert status == 200


def test_post_body_limits_and_bad_json(portal):
    status, _, _ = portal.request("POST", "/api/check-diff", b"x" * 70000, {"Content-Type": "application/json"})
    assert status == 413
    status, _, _ = portal.request("POST", "/api/check-diff", b"{nope", {"Content-Type": "application/json"})
    assert status == 400
    status, _, _ = portal.request("POST", "/api/check-diff", b"[1]", {"Content-Type": "application/json"})
    assert status == 400
    status, _ = portal.post_json("/api/slice-for-task", {"task": "x", "max_tokens": "abc"})
    assert status == 400


def test_codemode_disabled_by_default(portal, monkeypatch):
    status, body = portal.post_json("/api/codemode", {"code": "1+1"})
    assert status == 403 and body["ok"] is False
    monkeypatch.setenv("PORTAL_ENABLE_CODEMODE", "1")
    monkeypatch.setattr(
        "knowledge_portal.codemode.isolation.execute_codemode", lambda eng, code: {"echo": code}
    )
    status, body = portal.post_json("/api/codemode", {"code": "1+1"})
    assert status == 200 and body["result"] == {"echo": "1+1"}


def test_codemode_limit_errors_are_reported(portal, monkeypatch):
    monkeypatch.setenv("PORTAL_ENABLE_CODEMODE", "1")
    monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", "inline")
    status, body = portal.post_json("/api/codemode", {"code": "result = len(list(range(0, 50000000)))"})
    assert status == 400 and body["ok"] is False and "range" in body["error"]
    status, body = portal.post_json("/api/codemode", {"code": "result = __import__('os')"})
    assert status == 400 and body["ok"] is False


def test_csp_header_and_override(portal, monkeypatch):
    _, hdrs, _ = portal.request("GET", "/dashboard.html")
    assert hdrs["content-security-policy"] == PORTAL_CSP
    monkeypatch.setenv("PORTAL_CSP", "")
    _, hdrs, _ = portal.request("GET", "/dashboard.html")
    assert "content-security-policy" not in hdrs


def test_token_required_when_configured(portal, monkeypatch):
    monkeypatch.setenv("PORTAL_API_TOKEN", "s3cret")
    status, _ = portal.post_json("/api/check-diff", {})
    assert status == 401
    status, _ = portal.post_json("/api/check-diff", {}, {"Authorization": "Bearer s3cret"})
    assert status == 200


def test_startup_token_generation_logic():
    assert resolve_startup_token("127.0.0.1", {}) is None
    assert resolve_startup_token("localhost", {}) is None
    assert resolve_startup_token("::1", {}) is None
    tok = resolve_startup_token("0.0.0.0", {})  # nosec B104
    assert tok and len(tok) >= 32
    assert resolve_startup_token("0.0.0.0", {"PORTAL_READ_ONLY": "1"}) is None  # nosec B104
    assert resolve_startup_token("0.0.0.0", {"PORTAL_API_TOKEN": "x"}) is None  # nosec B104
    assert resolve_startup_token("203.0.113.5", {}) != resolve_startup_token("203.0.113.5", {})


def test_cli_serve_default_host_is_loopback():
    import argparse
    import inspect

    from knowledge_portal import cli

    import re

    src = inspect.getsource(cli)
    # tolerant of formatting: the --host option of `serve` must default to loopback
    assert re.search(r'add_argument\(\s*"--host",\s*default="127\.0\.0\.1"', src)
    assert not re.search(r'"--host",\s*default="0\.0\.0\.0"', src)
    assert argparse  # silence unused


# ---------------------------------------------------------------- file access
@pytest.mark.parametrize("rel", [".npmrc", ".ssh/id_rsa", ".aws/credentials", "../.npmrc", "blob.bin"])
def test_api_file_denies_secrets(portal, rel):
    status, hdrs, data = portal.request("GET", "/api/file?path=" + urllib.parse.quote(rel))
    assert status == 404
    assert b"SECRET" not in data and b"PRIVATE" not in data and b"aws_secret" not in data


def test_api_file_reads_allowed_text(portal):
    status, body = portal.get_json("/api/file?path=docs/readme.md")
    assert status == 200 and body["content"] == "# hello"


def test_api_file_size_limit(portal):
    (portal.project / "big.txt").write_text("a" * (2 * 1024 * 1024 + 10), encoding="utf-8")
    status, _ = portal.get_json("/api/file?path=big.txt")
    assert status == 413


def test_read_doc_denies_dotfiles(portal):
    eng = PortalMcpEngine(portal.project, portal.template / "data")
    for rel in (".npmrc", ".ssh/id_rsa", ".aws/credentials", "blob.bin"):
        assert "error" in eng.read_doc(rel), rel
    assert eng.read_doc("docs/readme.md")["content"] == "# hello"


def test_safe_resolve_under_rules(tmp_path):
    root = tmp_path
    (root / "a").mkdir()
    (root / "a" / "ok.md").write_text("x", encoding="utf-8")
    (root / "a" / "100%.md").write_text("x", encoding="utf-8")
    (root / "Dockerfile").write_text("x", encoding="utf-8")
    (root / ".hidden").write_text("x", encoding="utf-8")
    for bad in (".hidden", "a/.hidden", "a/x.pem", "a/x.tfstate", "a/id_rsa", "a/id_ed25519", "a/x.kdbx", "a/x.crt",
                "a/x.jks", "a/x.keystore", "..%2f..%2fetc/passwd", "%2e%2e/x", "a/%2e%2e/%2e%2e/x", "%2e%2ehidden",
                "a\\..\\..\\x"):
        assert safe_resolve_under(root, bad) is None, bad
        assert safe_resolve_under(root, bad, url_encoded=True) is None, bad
    assert safe_resolve_under(root, "a/ok.md") == (root / "a" / "ok.md").resolve()
    assert safe_resolve_under(root, "a/100%.md") == (root / "a" / "100%.md").resolve()
    assert safe_resolve_under(root, "a/ok%2emd", url_encoded=True) == (root / "a" / "ok.md").resolve()
    assert safe_resolve_under(root, "Dockerfile") == (root / "Dockerfile").resolve()


def test_template_assets_not_subject_to_text_allowlist(portal):
    (portal.template / "app.wasm").write_bytes(b"\x00asm")
    status, hdrs, data = portal.request("GET", "/app.wasm")
    assert status == 200 and data == b"\x00asm"
    status, _, _ = portal.request("GET", "/%2e%2e/%2e%2e/etc/passwd")
    assert status == 404


# ---------------------------------------------------------------- robustness
@pytest.mark.parametrize("url", [
    "/api/impact?target=x&depth=abc",
    "/api/context-pack?q=x&max_tokens=NaN",
    "/api/mission-pack?task=x&max_tokens=1e9",
    "/api/test-oracle?max_tests=zzz",
    "/api/search?q=x&limit=-",
])
def test_bad_int_params_return_400(portal, url):
    status, body = portal.get_json(url)
    assert status == 400 and body["ok"] is False


def test_qint_clamps():
    assert _qint({"n": ["99"]}, "n", 3, 1, 5) == 5
    assert _qint({"n": ["-4"]}, "n", 3, 1, 5) == 1
    assert _qint({}, "n", 3, 1, 5) == 3
    with pytest.raises(BadRequest):
        _qint({"n": ["x"]}, "n", 3, 1, 5)


def test_llms_txt_does_not_generate(portal):
    for name in ("llms.txt", "llms-full.txt"):
        status, _, _ = portal.request("GET", "/" + name)
        assert status == 404
        assert not (portal.template / name).exists()
    assert not list(portal.template.glob("llms*"))
    (portal.template / "llms.txt").write_text("hi", encoding="utf-8")
    status, _, data = portal.request("GET", "/llms.txt")
    assert status == 200 and data == b"hi"


def test_internal_errors_are_generic(portal, monkeypatch, capsys):
    def boom(self):
        raise RuntimeError("secret-internal-detail /etc/shadow")

    monkeypatch.setattr(PortalMcpEngine, "health_audit", boom)
    status, hdrs, data = portal.request("GET", "/api/health-audit")
    assert status == 500
    assert b"secret-internal-detail" not in data
    err = capsys.readouterr().err
    assert "secret-internal-detail" in err
    assert json.loads(err.strip().splitlines()[-1])["level"] == "error"


def test_sse_connection_cap(portal, monkeypatch):
    import threading

    sem = threading.BoundedSemaphore(1)
    monkeypatch.setattr("knowledge_portal.http.sse._SSE_SLOTS", sem)
    assert sem.acquire(blocking=False)
    status, body = portal.get_json("/api/live-events")
    assert status == 503


# ---------------------------------------------------------------- real data
def test_stats_are_computed(portal):
    graph = {
        "nodes": [
            {"id": "a", "label": "A", "path": "a.py", "community": 1},
            {"id": "b", "label": "B", "path": "b.py", "community": 1},
            {"id": "c", "label": "C", "path": "c.py", "community": 2},
            {"id": "d", "label": "D", "path": "d.py", "community": 2},
        ],
        "edges": [{"source": "a", "target": "b"}, {"source": "a", "target": "c"}],
    }
    (portal.template / "data" / "graph.json").write_text(json.dumps(graph), encoding="utf-8")
    status, body = portal.get_json("/api/stats")
    assert status == 200
    assert body["orphan_count"] == 1
    assert body["total_nodes"] == 4 and body["total_edges"] == 2 and body["communities"] == 2
    assert body["top_connected"][0]["id"] == "a" and body["top_connected"][0]["degree"] == 2
    assert body["total_words"] != 10000


def test_telemetry_reflects_rebuild_state_and_uptime(portal, monkeypatch):
    state = {"rebuilding": True, "phase": "scan", "processed": 2, "total": 4, "percent": 50, "message": "busy"}
    monkeypatch.setattr(PortalRequestHandler, "_rebuild_state", state)
    status, body = portal.get_json("/api/telemetry")
    assert status == 200
    assert body["rebuild"] == state
    assert body["rebuild"] is not state
    assert isinstance(body["host"]["uptime_sec"], int) and body["host"]["uptime_sec"] >= 0


def test_server_module_path():
    assert Path(__file__).exists()


@pytest.mark.parametrize(
    "rel",
    [
        "FROZEN/secret.py",
        "__PyCache__/x.py",
        "docs/readme.md.",
        "docs/readme.md ",
        "docs/readme.md::$DATA",
        "C:/Windows/win.ini",
        "C:secret.md",
        "id_rsa.",
        "docs /a.md",
    ],
)
def test_windows_name_aliases_are_rejected_on_every_platform(tmp_path, rel):
    """Trailing dot/space, ':' and case variants alias other names on Windows/macOS: refuse them everywhere."""
    from knowledge_portal.http.security import safe_resolve_under

    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "readme.md").write_text("x", encoding="utf-8")
    assert safe_resolve_under(tmp_path, rel) is None
