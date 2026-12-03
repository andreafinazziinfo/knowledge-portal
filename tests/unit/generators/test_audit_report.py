from __future__ import annotations

from knowledge_portal.generators.audit_report import (
    evaluate_quality_gate,
    render_markdown_report,
    render_sarif_report,
)


def test_audit_report_markdown_sarif_and_quality_gate():
    sample_report = {
        "summary": {"health_score": 82, "grade": "B", "total_modules": 40, "total_edges": 90, "cycle_count": 1, "layer_violation_count": 0},
        "radar": {"Zero Cycles": 85, "Layer Purity": 100},
        "cycles": [["a.py", "b.py"]],
        "health_v4": {
            "owasp_audit": {
                "findings_count": 1,
                "by_severity": {"CRITICAL": 1, "HIGH": 0, "MEDIUM": 0},
                "findings": [{"severity": "CRITICAL", "rule": "SQL_INJECTION_AST", "path": "api.py", "line": 12, "detail": "Dynamic SQL"}],
            },
            "reliability_ast": {"total_issues": 1, "async_blocking_count": 0, "missing_timeout_count": 1, "silent_except_count": 0, "async_blocking": [], "missing_timeout": [{"path": "svc.py", "line": 8, "call": "requests.get"}]},
            "api_governance": {"mutating_routes_scanned": 2, "unprotected_count": 0, "missing_response_model_count": 0, "unprotected_mutating_routes": []},
            "db_governance": {"n_plus_one_count": 0, "unbounded_select_count": 0, "unreferenced_tables_count": 0, "n_plus_one_loops": []},
            "observability": {"has_health_probe": True, "has_ready_probe": False, "prod_print_count": 0, "prod_console_log_count": 0},
            "test_quality": {"by_domain": [], "test_smells_count": 0},
            "supply_chain_and_ai": {"pyproject_unpinned_count": 0, "lockfiles_present": ["poetry.lock"], "context_bombs_count": 0},
        },
        "fix_queue": [{"priority": "P0", "category": "OWASP", "target": "api.py:12", "action": "Fix SQLi"}],
    }

    md = render_markdown_report(sample_report, project_name="DemoApp")
    assert "# Architectural & Security Health Report — DemoApp" in md
    assert "**82 / 100**" in md
    assert "Fix SQLi" in md

    sarif = render_sarif_report(sample_report)
    assert sarif["version"] == "2.1.0"
    assert len(sarif["runs"][0]["results"]) == 3  # 1 OWASP + 1 timeout + 1 cycle

    ok, reasons = evaluate_quality_gate(sample_report, min_score=80, max_cycles=2, max_critical=2)
    assert ok is True and reasons == []

    ok2, reasons2 = evaluate_quality_gate(sample_report, min_score=90, max_cycles=0, max_critical=0)
    assert ok2 is False and len(reasons2) == 3
