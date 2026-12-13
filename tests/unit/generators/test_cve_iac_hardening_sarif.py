from __future__ import annotations

import json
import textwrap
from pathlib import Path

from knowledge_portal.generators.audit_report import render_markdown_report, render_sarif_report
from knowledge_portal.generators.compliance_evidence import generate_compliance_evidence
from knowledge_portal.generators.cve_ingestor import generate_cve_report
from knowledge_portal.generators.iac_topology import generate_iac_topology
from knowledge_portal.mcp_server import PortalMcpEngine
from knowledge_portal.mcp.transport import handle_jsonrpc_request


def test_p03_iac_hardening_cve_ingestion_sarif_and_mcp(tmp_path: Path) -> None:
    wf = tmp_path / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "ci.yml").write_text(
        textwrap.dedent("""\
            name: CI
            on:
              pull_request_target:
              issue_comment:
            permissions: write-all
            jobs:
              build:
                runs-on: self-hosted
                steps:
                  - uses: actions/checkout@v4
                    with:
                      ref: ${{ github.event.pull_request.head.sha }}
                  - uses: actions/setup-python@v5
                  - uses: actions/setup-node@v4
                  - uses: actions/cache@v4
                  - uses: actions/upload-artifact@v4
                  - run: echo "${{ github.event.issue.title }}"
        """),
        encoding="utf-8",
    )
    (tmp_path / "docker-compose.yml").write_text(
        textwrap.dedent("""\
            services:
              api:
                image: myapp:1.0
                privileged: true
                network_mode: host
                volumes:
                  - /var/run/docker.sock:/var/run/docker.sock
        """),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    out.mkdir()
    (out / "sbom.cdx.json").write_text(
        json.dumps({
            "bomFormat": "CycloneDX",
            "specVersion": "1.5",
            "components": [{"name": "urllib3", "version": "1.26.5", "purl": "pkg:pypi/urllib3@1.26.5"}],
        }),
        encoding="utf-8",
    )
    (tmp_path / "pip-audit.json").write_text(
        json.dumps({
            "dependencies": [{
                "name": "urllib3",
                "version": "1.26.5",
                "vulns": [{"id": "GHSA-test-1", "aliases": ["CVE-2023-45803"], "severity": "CRITICAL", "fix_versions": ["2.0.7"], "description": "Cookie leak"}],
            }]
        }),
        encoding="utf-8",
    )

    iac = generate_iac_topology(tmp_path, out)
    iac_rules = [m["rule"] for m in iac["misconfigs"]]
    assert iac_rules.count("GHA_UNPINNED_ACTION") == 5
    assert "GHA_WRITE_ALL" in iac_rules
    assert "GHA_PULL_REQUEST_TARGET" in iac_rules
    assert "GHA_ISSUE_COMMENT_SELF_HOSTED" in iac_rules
    assert "GHA_SCRIPT_INJECTION" in iac_rules
    assert "COMPOSE_PRIVILEGED" in iac_rules
    assert "COMPOSE_DOCKER_SOCK" in iac_rules
    assert "COMPOSE_NO_HEALTHCHECK" in iac_rules

    cve = generate_cve_report(tmp_path, out)
    assert cve["available"] is True
    assert cve["summary"]["critical"] == 1
    assert cve["summary"]["sbom_correlated"] == 1
    sbom_after = json.loads((out / "sbom.cdx.json").read_text(encoding="utf-8"))
    assert len(sbom_after.get("vulnerabilities") or []) == 1

    comp = generate_compliance_evidence(tmp_path, out)
    by_ctrl = {f"{c['framework']}:{c['control_id']}": c for c in comp["controls"]}
    assert by_ctrl["ISO27001:A.8.8"]["status"] == "FAIL"
    assert by_ctrl["SOC2:CC6.6"]["status"] == "FAIL"

    sarif = render_sarif_report(
        {"health_v4": {"runtime_bugs_v2": {"findings": [{"rule": "VUE_VFOR_NO_KEY", "severity": "HIGH", "path": "a.vue", "line": 3, "detail": "missing key"}]}}},
        iac_topology=iac,
        cve_report=cve,
    )
    sarif_rules = {r["ruleId"] for r in sarif["runs"][0]["results"]}
    assert "KP-RUNTIME-VUE_VFOR_NO_KEY" in sarif_rules
    assert "KP-IAC-GHA_WRITE_ALL" in sarif_rules
    assert "KP-CVE-CVE-2023-45803" in sarif_rules

    md = render_markdown_report({"summary": {}, "health_v4": {}, "cve_report": cve, "db_health": {"hypertables_count": 2, "caggs_count": 3}})
    assert "Runtime Bugs v2" in md
    assert "CVE & SBOM" in md
    assert "2` Hypertables" in md

    eng = PortalMcpEngine(tmp_path, out)
    resp = handle_jsonrpc_request(eng, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "portal_cve_report", "arguments": {}}})
    assert resp is not None and not resp["result"]["isError"]
    assert "CVE-2023-45803" in resp["result"]["content"][0]["text"]
