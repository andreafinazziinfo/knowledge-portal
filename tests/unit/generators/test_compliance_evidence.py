from __future__ import annotations

import json
from pathlib import Path

from knowledge_portal.codemode.isolation import execute_codemode
from knowledge_portal.generators.compliance_evidence import generate_compliance_evidence
from knowledge_portal.mcp_server import PortalMcpEngine
from knowledge_portal.mcp.transport import handle_jsonrpc_request


def test_compliance_evidence_and_mcp_codemode_parity(tmp_path: Path):
    repo = tmp_path / "comp_repo"
    data_dir = tmp_path / "data"
    (repo / ".github" / "workflows").mkdir(parents=True)
    data_dir.mkdir()
    (repo / "LICENSE").write_text("Apache-2.0\n", encoding="utf-8")
    (repo / "SECURITY.md").write_text("# Security\n", encoding="utf-8")
    (repo / ".github" / "CODEOWNERS").write_text("* @team\n", encoding="utf-8")
    (repo / ".github" / "workflows" / "ci.yml").write_text("name: CI\n", encoding="utf-8")
    (repo / "llms.txt").write_text("# App\n", encoding="utf-8")
    (data_dir / "sbom.cdx.json").write_text(json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.5", "components": [{"name": "a"}]}), encoding="utf-8")
    (data_dir / "arch-health.json").write_text(json.dumps({"summary": {"cycle_count": 0}, "health_v4": {"owasp_audit": {"by_severity": {"CRITICAL": 0}}, "api_governance": {"unprotected_count": 0}, "observability": {"has_health_probe": True}, "supply_chain_and_ai": {"has_lockfile": True}}}), encoding="utf-8")

    ce = generate_compliance_evidence(repo, data_dir)
    assert ce["summary"]["overall_readiness_pct"] >= 90
    assert set(ce["frameworks"].keys()) == {"SOC2", "ISO27001", "EU_AI_ACT"}

    eng = PortalMcpEngine(project_dir=repo, data_dir=data_dir)
    rread = handle_jsonrpc_request(eng, {"jsonrpc": "2.0", "id": 99, "method": "resources/read", "params": {"uri": "portal://compliance"}})
    assert rread is not None and "SOC2" in rread["result"]["contents"][0]["text"]

    cm = execute_codemode(eng, "result = portal.compliance('SOC2')['summary']['overall_readiness_pct']")
    assert cm["ok"] is True and cm["result"] >= 90
