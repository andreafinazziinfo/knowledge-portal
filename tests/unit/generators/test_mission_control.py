from __future__ import annotations

import json
from pathlib import Path

from knowledge_portal.generators.mission_control import generate_mission_control


def test_mission_control_aggregator_and_anomalies(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    (data_dir / "arch-health.json").write_text(
        json.dumps({
            "summary": {"health_score": 64, "grade": "C", "cycle_count": 2, "orphan_count": 5},
            "runtime_bugs": [{"severity": "CRITICAL", "rule": "RB001"}],
            "health_v4": {"dead_code_symbols": {"summary": {"total_dead_symbols": 12}}},
        }),
        encoding="utf-8",
    )
    (data_dir / "cve-report.json").write_text(
        json.dumps({"summary": {"critical": 1, "high": 2, "total_vulnerabilities": 3}}),
        encoding="utf-8",
    )
    (data_dir / "compliance-evidence.json").write_text(
        json.dumps({"summary": {"readiness_pct": 85.0, "passed": 17, "total_controls": 20}}),
        encoding="utf-8",
    )
    (data_dir / "git-dag.json").write_text(
        json.dumps({"summary": {"total_worktrees": 18, "dirty_worktrees": 1, "stale_worktrees": 12, "open_prs_count": 4, "stacked_chains_count": 1, "workflows_count": 2}}),
        encoding="utf-8",
    )
    (data_dir / "adr-graph.json").write_text(
        json.dumps({"summary": {"total_adrs": 10, "proposed_count": 2, "total_runbooks": 3}}),
        encoding="utf-8",
    )

    payload = generate_mission_control(
        tmp_path,
        data_dir,
        hub_summary={"anomalies": [{"severity": "P2", "category": "Plugin", "title": "Plugin check", "detail": "OK"}]},
    )

    assert payload["kpis"]["health_score"] == 64
    assert payload["kpis"]["cve_critical_high"] == 3
    assert payload["kpis"]["dead_code_count"] == 12
    assert payload["kpis"]["compliance_score"] == 85.0
    assert payload["kpis"]["total_adrs"] == 10
    assert payload["kpis"]["total_runbooks"] == 3
    assert len(payload["subsystems"]) == 6
    assert any(a["severity"] == "P0" for a in payload["anomalies"])
    assert any(a["category"] == "Plugin" for a in payload["anomalies"])
    assert (data_dir / "mission-control.json").is_file()
    assert (data_dir / "mission_control.js").is_file()
