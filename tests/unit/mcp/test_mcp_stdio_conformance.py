"""MCP protocol conformance over a real stdio subprocess (standard and --code-mode)."""

from __future__ import annotations

import json
import queue
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from unit._helpers import REPO_ROOT

TIMEOUT_S = 60


class McpSession:
    """Line-delimited JSON-RPC client around ``knowledge-portal mcp``."""

    def __init__(self, project: Path, data: Path, *extra: str, cwd: Path) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "knowledge_portal.cli", "mcp", "--dir", str(project), "--data-dir", str(data),
             "--url", "http://127.0.0.1:18549", *extra],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
            cwd=str(cwd), env=_env(),
        )
        self._lines: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()
        self._next = 0

    def _pump(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self._lines.put(line)
        self._lines.put(None)

    def send_raw(self, text: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(text + "\n")
        self.proc.stdin.flush()

    def recv(self) -> dict:
        line = self._lines.get(timeout=TIMEOUT_S)
        if line is None:
            self.proc.wait(timeout=10)
        assert line is not None, f"server exited: {self.proc.poll()} stderr={self.stderr_tail()}"
        return json.loads(line)

    def call(self, method: str, params: object = None, **extra) -> dict:
        self._next += 1
        req: dict = {"jsonrpc": "2.0", "id": self._next, "method": method, **extra}
        if params is not None:
            req["params"] = params
        self.send_raw(json.dumps(req))
        resp = self.recv()
        assert resp["jsonrpc"] == "2.0"
        assert resp["id"] == self._next
        return resp

    def tool(self, name: str, arguments: object) -> dict:
        return self.call("tools/call", {"name": name, "arguments": arguments})

    def stderr_tail(self) -> str:
        if self.proc.poll() is None:
            return ""
        assert self.proc.stderr is not None
        return self.proc.stderr.read()[-2000:]

    def close(self) -> int:
        try:
            assert self.proc.stdin is not None
            self.proc.stdin.close()
            return self.proc.wait(timeout=30)
        finally:
            if self.proc.poll() is None:
                self.proc.kill()
            for stream in (self.proc.stdout, self.proc.stderr):
                if stream:
                    stream.close()


def _env() -> dict:
    import os

    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    return env


@pytest.fixture(scope="module")
def mcp_dirs(scan_env, tmp_path_factory):
    root = tmp_path_factory.mktemp("mcp_conf")
    data = root / "data"
    shutil.copytree(scan_env["data"], data)
    return scan_env["project"], data, root


@pytest.fixture(scope="module")
def session(mcp_dirs):
    project, data, root = mcp_dirs
    s = McpSession(project, data, cwd=root)
    yield s
    assert s.close() == 0


@pytest.fixture(scope="module")
def cm_session(mcp_dirs):
    project, data, root = mcp_dirs
    s = McpSession(project, data, "--code-mode", cwd=root)
    yield s
    assert s.close() == 0


def _minimal_args(schema: dict) -> dict:
    sample = {"string": "user", "integer": 1, "boolean": False, "array": ["app/models/user.py"], "object": {}, "number": 1}
    args = {}
    for key in schema.get("required") or []:
        prop = (schema.get("properties") or {}).get(key, {})
        args[key] = sample.get(prop.get("type", "string"), "x")
    return args


def _tool_text(resp: dict) -> str:
    assert "error" not in resp, resp
    content = resp["result"]["content"]
    assert content and content[0]["type"] == "text"
    return content[0]["text"]


# ---------------------------------------------------------------------------------------------------------
def test_initialize_handshake(session):
    resp = session.call("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
    res = resp["result"]
    assert isinstance(res["protocolVersion"], str) and res["protocolVersion"]
    assert {"tools", "resources", "prompts"} <= set(res["capabilities"])
    assert res["serverInfo"]["name"]
    session.send_raw(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))  # notification: no reply
    assert session.call("ping")["result"] == {}


def test_tools_list_shape(session):
    tools = session.call("tools/list")["result"]["tools"]
    assert len(tools) >= 30
    names = [t["name"] for t in tools]
    assert len(names) == len(set(names))
    for t in tools:
        assert t["name"].startswith("portal_")
        assert t["description"].strip()
        assert t["inputSchema"]["type"] == "object"
        for req in t["inputSchema"].get("required") or []:
            assert req in t["inputSchema"]["properties"]


def test_every_tool_with_minimal_args(session):
    tools = session.call("tools/list")["result"]["tools"]
    skipped = {"portal_codemode"}  # needs a program; covered below
    for t in tools:
        if t["name"] in skipped:
            continue
        resp = session.tool(t["name"], _minimal_args(t["inputSchema"]))
        text = _tool_text(resp)
        json.loads(text)  # every tool answers with JSON text
        assert isinstance(resp["result"]["isError"], bool), t["name"]


def test_every_tool_at_every_detail_level(session):
    tools = session.call("tools/list")["result"]["tools"]
    seen = 0
    for t in tools:
        enum = ((t["inputSchema"].get("properties") or {}).get("detail") or {}).get("enum")
        if not enum or t["name"] == "portal_codemode":
            continue
        sizes = {}
        for level in enum:
            resp = session.tool(t["name"], {**_minimal_args(t["inputSchema"]), "detail": level})
            sizes[level] = len(_tool_text(resp))
            seen += 1
        assert sizes["summary"] <= sizes["full"] + 4096, (t["name"], sizes)
    assert seen >= 40


def test_detail_pagination_and_sections(session):
    resp = session.tool("portal_health_audit", {"detail": "full", "limit": 1, "offset": 0})
    json.loads(_tool_text(resp))
    resp = session.tool("portal_health_audit", {"detail": "bogus"})
    json.loads(_tool_text(resp))  # unknown detail levels degrade gracefully (no crash)


def test_codemode_tool_in_standard_mode(session):
    resp = session.tool("portal_codemode", {"code": "result = 1 + 2"})
    payload = json.loads(_tool_text(resp))
    assert payload["result"] == 3
    bad = session.tool("portal_codemode", {"code": "result = ().__class__"})
    assert bad["result"]["isError"] is True


def test_resources_list_and_read_all(session):
    resources = session.call("resources/list")["result"]["resources"]
    assert len(resources) >= 10
    uris = [r["uri"] for r in resources]
    assert len(uris) == len(set(uris))
    for r in resources:
        assert r["uri"].startswith("portal://") and r["name"] and r["mimeType"]
        out = session.call("resources/read", {"uri": r["uri"]})
        contents = out["result"]["contents"]
        assert contents and contents[0]["uri"] == r["uri"] and isinstance(contents[0]["text"], str)
        if r["mimeType"] == "application/json":
            json.loads(contents[0]["text"])


def test_resource_unknown_uri_is_invalid_params(session):
    resp = session.call("resources/read", {"uri": "portal://nope"})
    assert resp["error"]["code"] == -32602
    resp = session.call("resources/read", {"uri": "file:///etc/passwd"})
    assert resp["error"]["code"] == -32602


def test_prompts_list_and_get(session):
    prompts = session.call("prompts/list")["result"]["prompts"]
    assert {p["name"] for p in prompts} >= {"audit_pr_impact", "onboard_module"}
    for p in prompts:
        arg = {a["name"]: "app" for a in p.get("arguments", [])}
        resp = session.call("prompts/get", {"name": p["name"], "arguments": arg})
        msgs = resp["result"]["messages"]
        assert msgs and msgs[0]["role"] == "user" and msgs[0]["content"]["type"] == "text"
    assert session.call("prompts/get", {"name": "nope"})["error"]["code"] == -32602


@pytest.mark.parametrize("method", ["nope", "tools/nope", "", "initialize/x", "TOOLS/LIST"])
def test_unknown_method_is_method_not_found(session, method):
    resp = session.call(method)
    assert resp["error"]["code"] == -32601
    assert "result" not in resp


def test_unknown_tool_is_method_not_found(session):
    resp = session.tool("portal_does_not_exist", {})
    assert resp["error"]["code"] == -32601


def test_malformed_json_is_parse_error_and_server_survives(session):
    for junk in ["{not json", "{\"jsonrpc\": \"2.0\", \"id\": 1,", "}{", "\u0000", "nul"]:
        session.send_raw(junk)
        resp = session.recv()
        assert resp["error"]["code"] == -32700
        assert resp["id"] is None
    assert session.call("ping")["result"] == {}


def test_blank_lines_ignored_and_notifications_silent(session):
    session.send_raw("")
    session.send_raw("   ")
    session.send_raw(json.dumps({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}}))
    assert session.call("ping")["result"] == {}


def test_invalid_arguments_are_tool_errors_not_crashes(session):
    cases = [
        ("portal_search", {}),                                   # missing required
        ("portal_search", {"query": "x", "bogus": 1}),           # unknown key
        ("portal_search", "not-an-object"),
        ("portal_search", [1, 2]),
        ("portal_search", {"query": "x", "limit": "NaN"}),
        ("portal_search", {"query": "x", "limit": -5}),
        ("portal_search", {"query": "x", "limit": 10 ** 30}),
        ("portal_search", {"query": None}),
        ("portal_read_doc", {"path": "../../etc/passwd"}),
        ("portal_read_doc", {"path": "/etc/passwd"}),
        ("portal_read_doc", {"path": "..%2f..%2fetc%2fpasswd"}),
        ("portal_read_doc", {"path": "a\u0000b"}),
        ("portal_graph_neighbors", {"node_id": "x", "depth": 10 ** 9}),
        ("portal_impact", {"target": "x", "max_depth": -1}),
        ("portal_context_pack", {"topic": "x", "max_tokens": 0}),
        ("portal_validate_change", {"paths": "not-a-list"}),
        ("portal_validate_change", {"paths": [1, {"a": 1}]}),
        ("portal_pr_context", {"base": "--output=/tmp/x"}),
        ("portal_pr_context", {"base": "a b"}),
        ("portal_check_diff", {"files": ["-x"], "base": "--upload-pack=sh"}),
        ("portal_config_matrix", {"drift_only": "maybe"}),
    ]
    for name, args in cases:
        resp = session.tool(name, args)
        assert "result" in resp or resp["error"]["code"] in (-32602, -32601), (name, args, resp)
        if "result" in resp:
            json.loads(_tool_text(resp))
    assert session.call("ping")["result"] == {}  # still alive


def test_oversized_arguments_are_rejected_cleanly(session):
    resp = session.tool("portal_search", {"query": "A" * 5_000})
    assert "result" in resp or "error" in resp
    resp = session.tool("portal_codemode", {"code": "x = 1\n" * 100_000})
    assert resp["result"]["isError"] is True
    resp = session.tool("portal_validate_change", {"paths": [f"f{i}.py" for i in range(5000)]})
    assert "result" in resp or "error" in resp
    assert session.call("ping")["result"] == {}


@pytest.mark.xfail(
    strict=False,
    reason="BUG (interpreter-dependent): json.loads raises RecursionError, not JSONDecodeError, on very deeply nested "
    "input on Python < 3.12, and run_mcp_stdio does not catch it, so the server process exits.",
)
def test_deep_nesting_does_not_crash(mcp_dirs):
    project, data, root = mcp_dirs
    s = McpSession(project, data, cwd=root)
    try:
        deep = "[" * 100_000 + "]" * 100_000
        s.send_raw('{"jsonrpc":"2.0","id":100,"method":"ping","params":' + deep + "}")
        resp = s.recv()
        assert resp["id"] in (100, None)
        assert s.call("ping")["result"] == {}
    finally:
        s.close()


def test_non_string_and_unusual_ids_roundtrip(session):
    for ident in ("abc", 0, 2 ** 40, 1.5, "ü"):
        session.send_raw(json.dumps({"jsonrpc": "2.0", "id": ident, "method": "ping"}))
        assert session.recv()["id"] == ident


def test_unicode_payloads(session):
    resp = session.tool("portal_search", {"query": "日本語 \U0001F680 \U0000202e"})
    json.loads(_tool_text(resp))


# ---- robustness bugs found by this suite (strict xfail: flips to failure once fixed) ---------------------------
_CRASH_CASES = {
    "non_object_array": "[1]",
    "non_object_number": "1",
    "non_object_string": '"x"',
    "non_object_null": "null",
    "params_not_object": '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":"x"}',
    "tool_name_unhashable": '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":["a"]}}',
    "resource_params_list": '{"jsonrpc":"2.0","id":1,"method":"resources/read","params":[1]}',
    "search_query_is_list": '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"portal_search","arguments":{"query":["a"]}}}',
    "search_query_huge": json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": "portal_search", "arguments": {"query": "A" * 2_000_000}}}),
}


@pytest.mark.xfail(
    strict=True,
    reason="BUG: handle_jsonrpc_request / run_mcp_stdio crash (uncaught AttributeError/TypeError/sqlite3.OperationalError, "
    "process exits) on non-object requests, non-object params, unhashable tool names, non-string 'query' and a 2 MB search "
    "query; the stdio loop should catch per-request exceptions and reply -32600/-32602/-32603 (or a tool isError result).",
)
@pytest.mark.parametrize("payload", list(_CRASH_CASES.values()), ids=list(_CRASH_CASES))
def test_malformed_requests_do_not_kill_the_server(mcp_dirs, payload):
    project, data, root = mcp_dirs
    s = McpSession(project, data, cwd=root)
    try:
        s.send_raw(payload)
        resp = s.recv()
        if "error" in resp:
            assert resp["error"]["code"] in (-32600, -32602, -32603)
        else:
            assert resp["result"]["isError"] is True
        assert s.call("ping")["result"] == {}
    finally:
        s.close()


# ---- Code Mode (--code-mode) -------------------------------------------------------------------------------------
def test_code_mode_exposes_exactly_two_tools(cm_session):
    cm_session.call("initialize", {})
    tools = cm_session.call("tools/list")["result"]["tools"]
    assert sorted(t["name"] for t in tools) == ["portal_codemode", "portal_discover"]
    assert len(json.dumps(tools)) < 8000  # the compact schema is the point of this mode


def test_code_mode_discover_and_execute(cm_session):
    out = json.loads(_tool_text(cm_session.tool("portal_discover", {})))
    assert out
    out = json.loads(_tool_text(cm_session.tool("portal_discover", {"topic": "search"})))
    assert out
    res = cm_session.tool("portal_codemode", {"code": "r = portal.search('user', 3)\nresult = len(r['results']) >= 0"})
    payload = json.loads(_tool_text(res))
    assert payload["ok"] is True and payload["result"] is True
    assert payload["isolation"] in ("pool", "process", "inline")


@pytest.mark.parametrize("code", [
    "result = ().__class__.__bases__",
    "import os",
    "result = open('/etc/passwd').read()",
    "result = __import__('os')",
    "result = eval('1')",
    "def f():\n    return 1",
    "x = 1 +",
    "",
    "result = 'x' * 10 ** 9",
    "while True:\n    pass",
])
def test_code_mode_rejects_hostile_programs(cm_session, code):
    resp = cm_session.tool("portal_codemode", {"code": code})
    assert resp["result"]["isError"] is True
    assert json.loads(_tool_text(resp))


@pytest.mark.xfail(
    strict=True,
    reason="FINDING: --code-mode only hides tools from tools/list; tools/call still dispatches every portal_* tool, "
    "so the 2-tool surface is advisory rather than enforced.",
)
def test_code_mode_hides_regular_tools(cm_session):
    resp = cm_session.tool("portal_search", {"query": "user"})
    assert "error" in resp or resp["result"]["isError"]
    assert cm_session.call("ping")["result"] == {}


def test_code_mode_args_validation(cm_session):
    assert cm_session.tool("portal_codemode", {})["result"]["isError"] is True
    assert cm_session.tool("portal_codemode", {"code": 5})["result"]["isError"] is True
    assert cm_session.tool("portal_codemode", "x")["result"]["isError"] is True
