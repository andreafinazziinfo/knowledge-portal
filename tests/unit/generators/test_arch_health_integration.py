from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.arch_health import generate_arch_health
from knowledge_portal.generators.audit_report import render_markdown_report, render_sarif_report
from knowledge_portal.mcp_server import PortalMcpEngine
from knowledge_portal.mcp.transport import handle_jsonrpc_request


# ── End-to-End Arch Health + MCP v2 + SARIF + Tab 10 ─────────────────────────
def test_p1_p2_arch_health_mcp_and_sarif_integration(tmp_path: Path) -> None:
    proj = tmp_path / "repo"
    data = tmp_path / "data"
    (proj / "migration").mkdir(parents=True)
    (proj / "migration" / "01_drop.sql").write_text("DROP TABLE old_tbl;\n", encoding="utf-8")
    (proj / "app.py").write_text("def orphan_fn():\n    return 1\n", encoding="utf-8")

    rep = generate_arch_health(data, project_dir=proj)
    hv4 = rep["health_v4"]
    assert "dead_code_symbols" in hv4
    assert "quality_telemetry" in hv4
    assert "migration_sre" in hv4
    assert "frontend_hygiene" in hv4
    assert "semantic_clones" in hv4

    md = render_markdown_report(rep, project_name="Demo")
    assert "Dead Code" in md
    assert "Migration Safety & SRE" in md
    assert "AST Semantic Clones" in md

    sarif = render_sarif_report(rep)
    rule_ids = {r["ruleId"] for r in sarif["runs"][0]["results"]}
    assert "KP-MIGSRE-SQL_DESTRUCTIVE_DDL" in rule_ids

    eng = PortalMcpEngine(proj, data)
    res_dc = handle_jsonrpc_request(eng, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "portal_dead_code", "arguments": {}}})
    assert res_dc is not None and "python_dead_symbols" in res_dc["result"]["content"][0]["text"]
    res_da = handle_jsonrpc_request(eng, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "portal_deep_audit", "arguments": {}}})
    assert res_da is not None and "migration_sre" in res_da["result"]["content"][0]["text"]
