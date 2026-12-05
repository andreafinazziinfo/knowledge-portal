"""In-process sweep of the whole MCP surface (tools, resources, prompts) against a scanned project.

The stdio subprocess suite proves protocol behaviour; this one makes the same calls in-process so
coverage can see them, and additionally exercises engines whose data files are missing (generator fallbacks).
"""

from __future__ import annotations

import json
import shutil

import pytest

from knowledge_portal.mcp_server import PortalMcpEngine
from knowledge_portal.mcp.transport import handle_jsonrpc_request


@pytest.fixture(scope="module")
def engine(scan_env, tmp_path_factory):
    data = tmp_path_factory.mktemp("mcp_inproc") / "data"
    shutil.copytree(scan_env["data"], data)
    return PortalMcpEngine(project_dir=scan_env["project"], data_dir=data, portal_url="http://127.0.0.1:18549")


def _rpc(engine, method, params=None, code_mode=False, rid=1):
    req = {"jsonrpc": "2.0", "id": rid, "method": method}
    if params is not None:
        req["params"] = params
    return handle_jsonrpc_request(engine, req, code_mode=code_mode)


def _args(schema):
    sample = {"string": "user", "integer": 1, "boolean": False, "array": ["app/models/user.py"], "object": {}}
    return {k: sample.get((schema.get("properties", {}).get(k) or {}).get("type", "string"), "x") for k in schema.get("required") or []}


def test_every_tool_every_detail(engine):
    tools = _rpc(engine, "tools/list")["result"]["tools"]
    assert len(tools) >= 30
    for t in tools:
        if t["name"] == "portal_codemode":
            continue
        base = _args(t["inputSchema"])
        enum = ((t["inputSchema"].get("properties") or {}).get("detail") or {}).get("enum") or [None]
        for lvl in enum:
            args = {**base, **({"detail": lvl} if lvl else {})}
            resp = _rpc(engine, "tools/call", {"name": t["name"], "arguments": args})
            assert "result" in resp, (t["name"], resp)
            json.loads(resp["result"]["content"][0]["text"])


def test_tools_with_rich_arguments(engine):
    calls = {
        "portal_search": {"query": "user", "limit": 2, "detail": "compact", "section": "results", "path_prefix": "app"},
        "portal_graph_neighbors": {"node_id": "app/models/user.py", "depth": 2},
        "portal_impact": {"target": "app/models/user.py", "max_depth": 2},
        "portal_context_pack": {"topic": "user", "max_tokens": 300},
        "portal_mission_pack": {"task": "add field to user", "max_tokens": 800},
        "portal_slice_for_task": {"task": "order service", "max_tokens": 500, "focus_paths": ["app/services"]},
        "portal_check_diff": {"files": ["app/models/user.py"], "base": "HEAD", "max_tokens": 400},
        "portal_handoff_pack": {"task": "t", "files": ["app/models/user.py"], "max_tokens": 400},
        "portal_test_oracle": {"files": ["app/models/user.py"], "symbols": ["User"], "max_tests": 3, "include_slow": True},
        "portal_validate_change": {"paths": ["app/models/user.py", "../outside.py"]},
        "portal_vertical_slice": {"query": "user", "layer": "api", "detail": "full"},
        "portal_async_topology": {"kind": "celery", "query": "x", "detail": "full"},
        "portal_contract": {"kind": "drift", "query": "user", "detail": "compact"},
        "portal_sarif_findings": {"tool": "ruff", "severity": "error", "detail": "full"},
        "portal_compliance": {"framework": "soc2"},
        "portal_config_matrix": {"drift_only": True},
        "portal_git_dag": {"refresh": True},
        "portal_mission_control": {"refresh": True},
        "portal_adr_graph": {"domain": "x", "status": "accepted"},
        "portal_call_chain": {"symbol": "create_user", "max_depth": 2},
        "portal_read_doc": {"path": "docs/architecture.md"},
        "portal_db_schema": {"table": "users"},
        "portal_process_flow": {"query": "login", "limit": 2},
        "portal_stack": {"query": "py"},
        "portal_api_catalog": {"query": "users"},
    }
    for name, args in calls.items():
        resp = _rpc(engine, "tools/call", {"name": name, "arguments": args})
        assert "result" in resp, (name, resp)
        json.loads(resp["result"]["content"][0]["text"])


def test_alias_normalisation_reported(engine):
    resp = _rpc(engine, "tools/call", {"name": "portal_search", "arguments": {"q": "user"}})
    payload = json.loads(resp["result"]["content"][0]["text"])
    assert payload["_normalized_args"] == {"q": "query"}


def test_all_resources_and_prompts(engine):
    for r in _rpc(engine, "resources/list")["result"]["resources"]:
        out = _rpc(engine, "resources/read", {"uri": r["uri"]})
        assert out["result"]["contents"][0]["uri"] == r["uri"], r["uri"]
    assert _rpc(engine, "resources/read", {"uri": "portal://nope"})["error"]["code"] == -32602
    for pname, arg in (("audit_pr_impact", {"target": "x"}), ("onboard_module", {"module": "m"}), ("audit_pr_impact", {}), ("onboard_module", None)):
        out = _rpc(engine, "prompts/get", {"name": pname, "arguments": arg})
        assert out["result"]["messages"][0]["role"] == "user"
    assert _rpc(engine, "prompts/get", {"name": "zzz"})["error"]["code"] == -32602
    assert _rpc(engine, "prompts/list")["result"]["prompts"]


def test_protocol_envelope_rules(engine):
    assert handle_jsonrpc_request(engine, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert handle_jsonrpc_request(engine, {"jsonrpc": "2.0", "method": "ping"}) is None  # no id => notification
    assert _rpc(engine, "initialize", {})["result"]["serverInfo"]["name"]
    assert _rpc(engine, "ping")["result"] == {}
    assert _rpc(engine, "nope")["error"]["code"] == -32601
    assert _rpc(engine, "tools/call", {"name": "nope", "arguments": {}})["error"]["code"] == -32601
    assert _rpc(engine, "tools/call", {"name": "portal_search"})["result"]["isError"] is True
    assert _rpc(engine, "tools/call", {"name": "portal_pr_context", "arguments": {"base": "-x"}})["result"]["isError"] is True


def test_code_mode_surface(engine):
    tools = _rpc(engine, "tools/list", code_mode=True)["result"]["tools"]
    assert {t["name"] for t in tools} == {"portal_discover", "portal_codemode"}
    r = _rpc(engine, "tools/call", {"name": "portal_codemode", "arguments": {"code": "result = len(portal.search('user')['results']) >= 0"}}, code_mode=True)
    assert json.loads(r["result"]["content"][0]["text"])["result"] is True
    for topic in ("", "search", "bogus"):
        r = _rpc(engine, "tools/call", {"name": "portal_discover", "arguments": {"topic": topic}}, code_mode=True)
        assert r["result"]["isError"] is False
    r = _rpc(engine, "tools/call", {"name": "portal_codemode", "arguments": {"code": "result = ().__class__"}}, code_mode=True)
    assert r["result"]["isError"] is True


def test_engine_without_data_files_falls_back_to_generators(scan_env, tmp_path):
    empty = PortalMcpEngine(project_dir=scan_env["project"], data_dir=tmp_path / "nodata")
    (tmp_path / "nodata").mkdir()
    for name, args in (
        ("portal_health_audit", {}), ("portal_api_catalog", {}), ("portal_arch_diff", {}), ("portal_config_matrix", {}),
        ("portal_iac_topology", {}), ("portal_ai_registry", {}), ("portal_compliance", {}), ("portal_cve_report", {}),
        ("portal_dead_code", {}), ("portal_deep_audit", {}), ("portal_git_dag", {}), ("portal_adr_graph", {}),
        ("portal_mission_control", {}), ("portal_search", {"query": "user"}), ("portal_stack", {}), ("portal_db_schema", {}),
        ("portal_process_flow", {}), ("portal_graph_neighbors", {"node_id": "x"}), ("portal_impact", {"target": "x"}),
    ):
        resp = _rpc(empty, "tools/call", {"name": name, "arguments": args})
        assert "result" in resp, (name, resp)


def test_code_mode_rejects_regular_tools_in_tools_call(engine):
    for name in ("portal_search", "portal_read_doc", "portal_health_audit"):
        resp = _rpc(engine, "tools/call", {"name": name, "arguments": {"query": "x", "path": "x"}}, code_mode=True)
        assert resp["error"]["code"] == -32601, name
    assert "result" in _rpc(engine, "tools/call", {"name": "portal_discover", "arguments": {}}, code_mode=True)


@pytest.mark.parametrize(
    ("req", "code"),
    [
        ([1], -32600),
        (1, -32600),
        ("x", -32600),
        (None, -32600),
        ({"jsonrpc": "2.0", "id": [1], "method": "ping"}, -32600),
        ({"jsonrpc": "2.0", "id": 1, "method": ["ping"]}, -32600),
        ({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": "x"}, -32602),
        ({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": [1]}, -32602),
        ({"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": [1]}, -32602),
        ({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": ["a"]}}, -32602),
        (
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "prompts/get",
                "params": {"name": "audit_pr_impact", "arguments": [1]},
            },
            -32602,
        ),
    ],
)
def test_malformed_requests_get_jsonrpc_errors(engine, req, code):
    resp = handle_jsonrpc_request(engine, req)
    assert resp is not None and resp["error"]["code"] == code


@pytest.mark.parametrize(
    "args",
    [
        {"query": ["a"]},
        {"query": 5},
        {"query": "A" * 10_001},
        {"query": "a", "limit": "5"},
        {"query": "a", "limit": True},
    ],
)
def test_search_argument_types_are_validated(engine, args):
    resp = _rpc(engine, "tools/call", {"name": "portal_search", "arguments": args})
    assert resp["result"]["isError"] is True
    assert json.loads(resp["result"]["content"][0]["text"])["error"] == "invalid_arguments"


def test_unexpected_handler_failure_becomes_internal_error(engine, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(type(engine), "health_audit", boom)
    resp = _rpc(engine, "tools/call", {"name": "portal_health_audit", "arguments": {}})
    assert resp["error"]["code"] == -32603


def test_read_doc_accepts_max_chars(engine):
    full = engine.read_doc("docs/architecture.md")
    capped = engine.read_doc("docs/architecture.md", max_chars=10)
    if "content" in full and len(full["content"]) > 10:
        assert len(capped["content"]) == 10 and capped["truncated"] is True
