from __future__ import annotations

import json
from pathlib import Path

from knowledge_portal.codemode.isolation import execute_codemode
from knowledge_portal.indexer.fts_engine import FtsSearchEngine
from knowledge_portal.mcp_server import PortalMcpEngine
from knowledge_portal.mcp.transport import handle_jsonrpc_request


def test_ai_mission_pack_invariants_and_hybrid_search(tmp_path: Path):
    repo = tmp_path / "ai_repo"
    data_dir = tmp_path / "data"
    repo.mkdir()
    data_dir.mkdir()
    (repo / "auth.py").write_text('@app.post("/login")\ndef login(): return token_helper()\n', encoding="utf-8")
    (repo / "token_helper.py").write_text("def token_helper(): return 'jwt'\n", encoding="utf-8")
    (data_dir / "omni-search-index.json").write_text(
        json.dumps([{"name": "auth.py", "category": "code", "path": "auth.py", "tab": "reader", "subtitle": "login auth"}]),
        encoding="utf-8",
    )
    (data_dir / "graph.json").write_text(
        json.dumps({
            "nodes": [{"id": "auth.py", "path": "auth.py"}, {"id": "token_helper.py", "path": "token_helper.py"}],
            "edges": [{"source": "auth.py", "target": "token_helper.py"}],
        }),
        encoding="utf-8",
    )

    # Hybrid FTS5 + 1-hop graph expansion
    fts = FtsSearchEngine(data_dir)
    res_exp = fts.search("auth", limit=10, expand_graph=True)
    assert any(r.get("path") == "token_helper.py" and r.get("graph_expanded") for r in res_exp)

    # MCP Mission Pack & Invariants & Validate Change
    eng = PortalMcpEngine(project_dir=repo, data_dir=data_dir)
    val_bad = eng.validate_change(["core/frozen/secret.py"])
    assert val_bad["allowed"] is False
    assert val_bad["violations"][0]["rule"] == "P4_FROZEN_GATE"

    mp = eng.mission_pack("auth", max_tokens=2000)
    assert "# AI Mission Pack: auth" in mp["markdown"]
    assert mp["estimated_tokens"] <= 2000

    inv_res = handle_jsonrpc_request(eng, {"jsonrpc": "2.0", "id": 10, "method": "resources/read", "params": {"uri": "portal://invariants"}})
    assert inv_res is not None and "P4_FROZEN_GATE" in inv_res["result"]["contents"][0]["text"]

    cm = execute_codemode(eng, "result = portal.validate_change(['frozen/x.py'])['allowed']")
    assert cm["ok"] is True and cm["result"] is False
