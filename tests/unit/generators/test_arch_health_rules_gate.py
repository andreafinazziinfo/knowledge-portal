from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from knowledge_portal.generators.arch_health import evaluate_arch_rules, generate_arch_health
from knowledge_portal.generators.audit_report import evaluate_quality_gate


def test_arch_rules_fitness_gate_and_cli_exit_code(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    data = tmp_path / "data"
    proj.mkdir()
    data.mkdir()

    graph = {
        "nodes": [
            {"id": "n1", "path": "app/domain/frozen/core.py"},
            {"id": "n2", "path": "app/api/routes.py"},
            {"id": "n3", "path": "app/services/bridge.py"},
        ],
        "edges": [
            {"source": "n1", "target": "n2"},
            {"source": "n3", "target": "n1"},
        ],
    }
    (data / "graph.json").write_text(json.dumps(graph), encoding="utf-8")

    # 1. Failing rule (ERROR severity)
    rules_fail = {
        "rules": [
            {
                "id": "no-frozen-reverse",
                "from": "app/domain/**/frozen/**",
                "forbid": "app/api/**",
                "severity": "ERROR",
                "message": "Frozen domain must not depend on API layer",
            }
        ]
    }
    (proj / ".arch-rules.json").write_text(json.dumps(rules_fail), encoding="utf-8")

    fg_fail = evaluate_arch_rules(graph, project_dir=proj)
    assert fg_fail["available"] is True
    assert fg_fail["rules_count"] == 1
    assert fg_fail["violations_count"] == 1
    assert fg_fail["errors_count"] == 1
    assert fg_fail["passed"] is False

    report = generate_arch_health(data, project_dir=proj)
    assert report["fitness_gate"]["passed"] is False
    ok, reasons = evaluate_quality_gate(report)
    assert ok is False
    assert any("no-frozen-reverse" in r for r in reasons)

    # Verify CLI `knowledge-portal gate` returns non-zero exit code
    proc_fail = subprocess.run(
        [sys.executable, "-m", "knowledge_portal.cli", "gate", "--dir", str(proj), "--data-dir", str(data)],
        capture_output=True,
        text=True, encoding="utf-8", errors="replace",
        check=False,
    )
    assert proc_fail.returncode != 0

    # 2. Passing rule (with allow_from)
    rules_pass = {
        "rules": [
            {
                "id": "only-bridge-to-frozen",
                "from": "**",
                "forbid": "app/domain/**/frozen/**",
                "allow_from": ["app/services/bridge.py"],
                "severity": "ERROR",
            }
        ]
    }
    (proj / ".arch-rules.json").write_text(json.dumps(rules_pass), encoding="utf-8")
    generate_arch_health(data, project_dir=proj)

    proc_pass = subprocess.run(
        [sys.executable, "-m", "knowledge_portal.cli", "gate", "--dir", str(proj), "--data-dir", str(data)],
        capture_output=True,
        text=True, encoding="utf-8", errors="replace",
        check=False,
    )
    assert proc_pass.returncode == 0
