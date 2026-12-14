from __future__ import annotations

import json
from pathlib import Path

from knowledge_portal.mcp_server import PortalMcpEngine
from knowledge_portal.mcp.transport import handle_jsonrpc_request
from unit._helpers import _init_sample_git_repo


def test_mcp_v2_tools_resources_and_codemode(tmp_path: Path) -> None:
    repo = _init_sample_git_repo(tmp_path / "repo")
    adr_dir = repo / "docs" / "adr"
    adr_dir.mkdir(parents=True)
    (adr_dir / "ADR-010-core.md").write_text("# ADR-010: Core API\n\nStatus: Accepted\n", encoding="utf-8")

    data_dir = tmp_path / "data"
    engine = PortalMcpEngine(project_dir=repo, data_dir=data_dir)

    # Tools list includes the 3 new tools
    tlist = handle_jsonrpc_request(engine, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert tlist is not None
    tool_names = {t["name"] for t in tlist["result"]["tools"]}
    assert {"portal_git_dag", "portal_adr_graph", "portal_mission_control"}.issubset(tool_names)

    # Resources list includes the 3 new resources
    rlist = handle_jsonrpc_request(engine, {"jsonrpc": "2.0", "id": 2, "method": "resources/list"})
    assert rlist is not None
    res_uris = {r["uri"] for r in rlist["result"]["resources"]}
    assert {"portal://git-dag", "portal://adr-graph", "portal://mission-control"}.issubset(res_uris)

    # Call each tool and read each resource
    for idx, (tool_name, uri) in enumerate([
        ("portal_git_dag", "portal://git-dag"),
        ("portal_adr_graph", "portal://adr-graph"),
        ("portal_mission_control", "portal://mission-control"),
    ], start=10):
        tresp = handle_jsonrpc_request(engine, {"jsonrpc": "2.0", "id": idx, "method": "tools/call", "params": {"name": tool_name, "arguments": {}}})
        assert tresp is not None and not tresp["result"]["isError"]
        parsed_t = json.loads(tresp["result"]["content"][0]["text"])
        assert "schema_version" in parsed_t

        rresp = handle_jsonrpc_request(engine, {"jsonrpc": "2.0", "id": idx + 100, "method": "resources/read", "params": {"uri": uri}})
        assert rresp is not None
        parsed_r = json.loads(rresp["result"]["contents"][0]["text"])
        assert "schema_version" in parsed_r

    # CodeMode sandbox can call the 3 new SDK methods
    cm = engine.codemode_execute(
        "result = {'adrs': portal.adr_graph()['total_adrs'], 'wt': portal.git_dag()['summary']['total_worktrees'], 'ready': portal.mission_control()['kpis']['ai_readiness']}"
    )
    assert cm.get("ok") is True
    assert cm["result"]["adrs"] == 1
    assert cm["result"]["wt"] >= 1
    assert cm["result"]["ready"] == "READY"
