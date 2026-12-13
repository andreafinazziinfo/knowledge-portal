"""Report sections of ``generate_arch_health``: project-backed analyzers and their empty fallbacks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger

logger = get_logger(__name__)


def _load_dead_code(data_dir: Path, pdir: Path) -> dict[str, Any]:
    """``dead-code.json`` content, regenerated through the call graph when missing or unreadable."""
    from knowledge_portal.generators.call_graph import generate_call_graph

    dead_code_file = data_dir / "dead-code.json"
    dead_code_data: dict[str, Any]
    if dead_code_file.exists():
        try:
            dead_code_data = json.loads(dead_code_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.debug("dead-code.json unreadable, regenerating: %s", exc)
            dead_code_data = generate_call_graph(pdir, data_dir).get("dead_code") or {}
    else:
        dead_code_data = generate_call_graph(pdir, data_dir).get("dead_code") or {}
    return dead_code_data


def _extra_severity_rows(
    migration_sre: dict[str, Any], frontend_hygiene: dict[str, Any], dead_code_data: dict[str, Any]
) -> list[dict[str, Any]]:
    """Severity-summary rows for migration/SRE, frontend hygiene and dead code."""
    mig_sev = (migration_sre.get("migration_safety") or {}).get("by_severity") or {}
    sre_gaps = (migration_sre.get("sre_resilience") or {}).get("gaps") or []
    fe_findings = frontend_hygiene.get("findings") or []
    return [
        {
            "category": "Migration & SRE",
            "critical": int(mig_sev.get("CRITICAL", 0)),
            "high": int(mig_sev.get("HIGH", 0)) + sum(1 for g in sre_gaps if g.get("severity") == "HIGH"),
            "medium": int(mig_sev.get("MEDIUM", 0)) + sum(1 for g in sre_gaps if g.get("severity") == "MEDIUM"),
        },
        {
            "category": "Frontend & a11y",
            "critical": sum(1 for f in fe_findings if f.get("severity") == "CRITICAL"),
            "high": sum(1 for f in fe_findings if f.get("severity") == "HIGH"),
            "medium": sum(1 for f in fe_findings if f.get("severity") == "MEDIUM"),
        },
        {
            "category": "Dead Code",
            "critical": 0,
            "high": 0,
            "medium": int((dead_code_data.get("summary") or {}).get("vue_component_count", 0)),
        },
    ]


def fill_project_sections(report: dict[str, Any], data_dir: Path, pdir: Path, graph_data: dict[str, Any]) -> None:
    """Run the 8-pillar audit analyzers on ``pdir`` and store their results in ``report``."""
    from knowledge_portal.core import prefetch
    from knowledge_portal.generators.audit.coverage import analyze_coverage_reports
    from knowledge_portal.generators.audit.git_risk import analyze_git_crime_scene
    from knowledge_portal.generators.audit.health_v4 import analyze_health_v4
    from knowledge_portal.generators.audit.metrics import analyze_code_complexity_and_ai_readiness
    from knowledge_portal.generators.audit.security import analyze_extended_health_checks

    report["complexity"] = prefetch.take(f"complexity:{pdir}", lambda: analyze_code_complexity_and_ai_readiness(pdir))
    report["git_crime_scene"] = analyze_git_crime_scene(
        pdir, days=90, complexity=report["complexity"], graph_data=graph_data
    )
    report["coverage"] = analyze_coverage_reports(pdir)
    report["extended_checks"] = prefetch.take(f"extended:{pdir}", lambda: analyze_extended_health_checks(pdir))
    from knowledge_portal.generators.frontend_hygiene import analyze_frontend_hygiene
    from knowledge_portal.generators.migration_sre import analyze_migration_and_sre
    from knowledge_portal.generators.quality_telemetry import analyze_quality_telemetry

    quality_telemetry = analyze_quality_telemetry(pdir, data_dir=data_dir)
    if quality_telemetry.get("coverage", {}).get("available"):
        report["coverage"] = quality_telemetry["coverage"]
    migration_sre = prefetch.take(f"migration_sre:{pdir}", lambda: analyze_migration_and_sre(pdir))
    frontend_hygiene = analyze_frontend_hygiene(pdir)

    dead_code_data = _load_dead_code(data_dir, pdir)

    hv4 = analyze_health_v4(
        pdir,
        data_dir=data_dir,
        complexity=report["complexity"],
        git_crime_scene=report["git_crime_scene"],
        coverage=report["coverage"],
    )
    hv4["dead_code_symbols"] = dead_code_data
    hv4["quality_telemetry"] = quality_telemetry
    hv4["migration_sre"] = migration_sre
    hv4["frontend_hygiene"] = frontend_hygiene

    hv4["severity_summary"].extend(_extra_severity_rows(migration_sre, frontend_hygiene, dead_code_data))
    report["health_v4"] = hv4


def fill_empty_sections(report: dict[str, Any]) -> None:
    """Store the zeroed analyzer sections used when no project directory is available."""
    report["complexity"] = {
        "files_analyzed": 0,
        "avg_maintainability_index": None,
        "avg_mccabe": None,
        "top_complex_files": [],
        "perf_bloat": {"large_files_count": 0, "large_files": [], "sql_select_star_files": 0, "sql_smells": []},
        "ai_readiness": {
            "score": None,
            "docstring_coverage_pct": 0.0,
            "type_hint_coverage_pct": 0.0,
            "python_functions_analyzed": 0,
        },
    }
    report["git_crime_scene"] = {
        "available": False,
        "hotspots": [],
        "temporal_coupling": [],
        "bus_factor_risks": [],
    }
    report["coverage"] = {"available": False, "overall_pct": None, "files_measured": 0, "lowest_covered": []}
    report["extended_checks"] = {
        "code_clones": {"count": 0, "top_clones": []},
        "dependency_hygiene": {"unpinned_count": 0, "unpinned": []},
        "security_hygiene": {"findings_count": 0, "findings": []},
        "test_ratio": {"prod_files": 0, "test_files": 0, "ratio_pct": 0.0},
    }
    report["health_v4"] = {
        "codescene_risk": {"top_risks": [], "temporal_coupling_enriched": [], "bus_factor_by_domain": []},
        "owasp_audit": {
            "findings_count": 0,
            "by_severity": {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0},
            "findings": [],
        },
        "reliability_ast": {
            "total_issues": 0,
            "silent_except_count": 0,
            "missing_timeout_count": 0,
            "async_blocking_count": 0,
            "mutable_default_count": 0,
            "unclosed_resource_count": 0,
            "swallowed_exception_count": 0,
            "late_binding_closure_count": 0,
            "silent_except": [],
            "missing_timeout": [],
            "async_blocking": [],
            "mutable_defaults": [],
            "unclosed_resources": [],
            "swallowed_exceptions": [],
            "late_binding_closures": [],
        },
        "frontend_runtime_bugs": {
            "total_issues": 0,
            "by_rule": {},
            "by_severity": {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0},
            "findings": [],
        },
        "runtime_bugs_v2": {
            "total_issues": 0,
            "python_count": 0,
            "frontend_count": 0,
            "by_rule": {},
            "by_severity": {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0},
            "findings": [],
        },
        "observability": {
            "prod_print_count": 0,
            "prod_console_log_count": 0,
            "has_health_probe": False,
            "has_ready_probe": False,
            "probe_files": [],
            "samples": [],
        },
        "db_governance": {
            "n_plus_one_count": 0,
            "n_plus_one_loops": [],
            "unbounded_select_count": 0,
            "unbounded_selects": [],
            "unreferenced_tables_count": 0,
            "unreferenced_tables": [],
        },
        "api_governance": {
            "mutating_routes_scanned": 0,
            "unprotected_count": 0,
            "unprotected_mutating_routes": [],
            "missing_response_model_count": 0,
            "missing_response_model": [],
            "openapi_spec": {"present": False, "path": None, "age_days": None},
        },
        "test_quality": {"by_domain": [], "test_smells_count": 0, "test_smells": []},
        "supply_chain_and_ai": {
            "pyproject_unpinned_count": 0,
            "pyproject_unpinned": [],
            "lockfiles_present": [],
            "has_lockfile": False,
            "context_bombs_count": 0,
            "context_bombs": [],
            "llms_txt_drift": {"status": "missing", "path": None, "drift_hours": None},
        },
        "dead_code_symbols": {
            "summary": {
                "python_count": 0,
                "js_export_count": 0,
                "vue_component_count": 0,
                "js_count": 0,
                "total": 0,
            },
            "python_dead_symbols": [],
            "js_unused_exports": [],
            "vue_unused_components": [],
        },
        "quality_telemetry": {
            "available": False,
            "sources_found": [],
            "summary": {
                "sources_count": 0,
                "coverage_pct": None,
                "coverage_domains": 0,
                "junit_total": 0,
                "junit_failed": 0,
                "ruff_issues": 0,
                "mypy_errors": 0,
                "tsc_errors": 0,
            },
        },
        "migration_sre": {
            "migration_safety": {
                "files_scanned": 0,
                "total_issues": 0,
                "by_rule": {},
                "by_severity": {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0},
                "findings": [],
            },
            "sre_resilience": {"score_pct": 0, "gaps": [], "fstring_logging_count": 0},
            "findings": [],
        },
        "frontend_hygiene": {
            "summary": {
                "fe_files_scanned": 0,
                "lazy_route_coverage_pct": 100.0,
                "god_stores_count": 0,
                "has_error_boundary": False,
                "a11y_issues_count": 0,
                "total_issues": 0,
            },
            "findings": [],
        },
        "semantic_clones": {
            "method": "python_ast_normalized_v1",
            "functions_analyzed": 0,
            "clone_groups_count": 0,
            "duplicated_functions_count": 0,
            "top_clones": [],
        },
        "severity_summary": [],
    }


def fill_security_reports(report: dict[str, Any], data_dir: Path, project_dir: Path) -> None:
    """Store the CVE and SARIF reports of ``project_dir`` in ``report``."""
    from knowledge_portal.generators.cve_ingestor import generate_cve_report
    from knowledge_portal.generators.sarif_ingestor import generate_sarif_findings

    p_res = Path(project_dir).resolve()
    report["cve_report"] = generate_cve_report(p_res, data_dir)
    report["sarif_findings"] = generate_sarif_findings(p_res, data_dir)


def fill_empty_security_reports(report: dict[str, Any]) -> None:
    """Store the empty CVE and SARIF reports used when no project directory is available."""
    report["cve_report"] = {
        "available": False,
        "sources": [],
        "summary": {"total": 0, "critical": 0, "high": 0, "medium": 0, "low": 0, "sbom_correlated": 0},
        "vulnerabilities": [],
    }
    report["sarif_findings"] = {
        "available": False,
        "summary": {
            "available": False,
            "sources_count": 0,
            "sources": [],
            "total": 0,
            "critical": 0,
            "high": 0,
            "medium": 0,
            "low": 0,
            "by_tool": {},
            "by_severity": {},
        },
        "findings": [],
    }
