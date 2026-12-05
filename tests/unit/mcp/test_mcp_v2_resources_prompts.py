from __future__ import annotations

import json
from pathlib import Path

from knowledge_portal.codemode.isolation import execute_codemode
from knowledge_portal.mcp_server import PortalMcpEngine
from knowledge_portal.mcp.transport import handle_jsonrpc_request


def test_mcp_v2_resources_prompts_and_codemode_parity(tmp_path: Path):
    repo = tmp_path / "mcp_repo"
    data_dir = tmp_path / "data"
    repo.mkdir()
    data_dir.mkdir()
    (repo / "routes.py").write_text('@app.get("/ping")\ndef ping(): return "ok"\n', encoding="utf-8")
    (data_dir / "graph.json").write_text(json.dumps({"nodes": [], "edges": []}), encoding="utf-8")

    eng = PortalMcpEngine(project_dir=repo, data_dir=data_dir)
    init = handle_jsonrpc_request(eng, {"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init is not None
    caps = init["result"]["capabilities"]
    assert "resources" in caps and "prompts" in caps and "tools" in caps

    rlist = handle_jsonrpc_request(eng, {"jsonrpc": "2.0", "id": 2, "method": "resources/list"})
    assert rlist is not None and len(rlist["result"]["resources"]) >= 7

    rread = handle_jsonrpc_request(eng, {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": "portal://api-catalog"}})
    assert rread is not None and "/ping" in rread["result"]["contents"][0]["text"]

    plist = handle_jsonrpc_request(eng, {"jsonrpc": "2.0", "id": 4, "method": "prompts/list"})
    assert plist is not None and len(plist["result"]["prompts"]) == 2

    pget = handle_jsonrpc_request(eng, {"jsonrpc": "2.0", "id": 5, "method": "prompts/get", "params": {"name": "audit_pr_impact", "arguments": {"target": "routes.py"}}})
    assert pget is not None and "routes.py" in pget["result"]["messages"][0]["content"]["text"]

    cm = execute_codemode(eng, "result = len(portal.api_catalog()['endpoints'])")
    assert cm["ok"] is True and cm["result"] == 1
