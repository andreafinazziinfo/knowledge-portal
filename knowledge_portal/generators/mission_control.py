"""
Knowledge Portal — Executive Bento Mission Control Aggregator (ADR-081).
100% Python stdlib zero-dependency executive aggregator fusing:
- Architectural Health Score, Grade, Runtime Bugs v2, Dead Code, Quality Telemetry
- CI/CD & CVE vulnerability posture
- Compliance Readiness (SOC2 / ISO 27001 / EU AI Act)
- Git Worktree Hygiene & Stacked-PR DAG summary
- ADR Governance & Interactive Runbook Hub counts
- AI / LLM Registry & Mission Readiness
- Optional Hub Extension plugin summary slot (`hub_extension`)

Outputs `data/mission-control.json` and `data/mission_control.js`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _load_json_safe(path: Path) -> dict[str, Any]:
    """Load a JSON object from a file (empty dict when missing or invalid)."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _status_from_score(score: float | int, green: float = 80.0, amber: float = 60.0) -> str:
    """Traffic-light status: green at or above ``green``, amber at or above ``amber``, otherwise red."""
    if score >= green:
        return "green"
    if score >= amber:
        return "amber"
    return "red"


def _int(value: Any) -> int:
    """Coerce a value to int (0 when not numeric)."""
    return int(value or 0)


def _runtime_bugs_count(hv4: dict[str, Any], runtime_bugs: Any, h_sum: dict[str, Any]) -> int:
    """Runtime-bug total taken from the available v4/v2 report sections."""
    rb_v2 = hv4.get("runtime_bugs_v2") or {}
    rel_ast = hv4.get("reliability_ast") or {}
    fe_bugs = hv4.get("frontend_runtime_bugs") or {}
    v4_rb_count = _int(rb_v2.get("total_issues", 0))
    if v4_rb_count == 0 and (rel_ast or fe_bugs):
        v4_rb_count = _int(rel_ast.get("total_issues", 0)) + _int(fe_bugs.get("total_issues", 0))

    legacy_rb_count = len(runtime_bugs) if isinstance(runtime_bugs, list) else _int(h_sum.get("runtime_bugs_count", 0))
    return v4_rb_count if v4_rb_count > 0 else legacy_rb_count


def _critical_findings(hv4: dict[str, Any], legacy_lists: tuple[Any, Any, Any]) -> int:
    """Total of critical findings across the health sections."""
    rb_v2 = hv4.get("runtime_bugs_v2") or {}
    rel_ast = hv4.get("reliability_ast") or {}
    owasp_audit = hv4.get("owasp_audit") or {}
    mig_sre = hv4.get("migration_sre") or {}
    runtime_bugs, sre_findings, sec_findings = legacy_lists

    legacy_crit = sum(
        1
        for f in (list(runtime_bugs) + list(sre_findings) + list(sec_findings))
        if isinstance(f, dict) and str(f.get("severity", "")).upper() == "CRITICAL"
    )
    rb_v2_crit = _int((rb_v2.get("by_severity") or {}).get("CRITICAL", 0))
    if rb_v2_crit == 0 and rel_ast:
        rb_v2_crit = _int(rel_ast.get("async_blocking_count", 0))
    owasp_crit = _int((owasp_audit.get("by_severity") or {}).get("CRITICAL", 0))
    mig_crit = _int(((mig_sre.get("migration_safety") or {}).get("by_severity") or {}).get("CRITICAL", 0))
    sev_sum_crit = sum(
        _int(row.get("critical", 0)) for row in (hv4.get("severity_summary") or []) if isinstance(row, dict)
    )
    v4_crit = max(sev_sum_crit, rb_v2_crit + owasp_crit + mig_crit)
    return v4_crit if v4_crit > 0 else legacy_crit


def _runtime_metrics(health: dict[str, Any], h_sum: dict[str, Any]) -> dict[str, Any]:
    """Runtime Bugs v2 (ADR-080: prefer health_v4 structured telemetry, fallback to legacy top-level lists)."""
    hv4 = health.get("health_v4") or {}
    runtime_bugs = health.get("runtime_bugs") or []
    sre_findings = health.get("sre_findings") or []
    sec_findings = health.get("security_findings") or []
    owasp_audit = hv4.get("owasp_audit") or {}
    sre_gaps = ((hv4.get("migration_sre") or {}).get("sre_resilience") or {}).get("gaps") or []

    sre_count = (
        len(sre_gaps)
        if isinstance(sre_gaps, list) and sre_gaps
        else (len(sre_findings) if isinstance(sre_findings, list) else 0)
    )
    owasp_count = _int(owasp_audit.get("findings_count", 0)) or (
        len(sec_findings) if isinstance(sec_findings, list) else 0
    )
    return {
        "hv4": hv4,
        "runtime_bugs_count": _runtime_bugs_count(hv4, runtime_bugs, h_sum),
        "critical_findings": _critical_findings(hv4, (runtime_bugs, sre_findings, sec_findings)),
        "sre_count": sre_count,
        "owasp_count": owasp_count,
    }


def _dead_code_count(hv4: dict[str, Any], data_dir: Path) -> int:
    """Total dead symbols from the health report or dead-code.json."""
    dc_block = hv4.get("dead_code_symbols") or _load_json_safe(data_dir / "dead-code.json")
    dc_sum = dc_block.get("summary") or {} if isinstance(dc_block, dict) else {}
    return _int(dc_sum.get("total_dead_symbols", dc_sum.get("total", 0)))


def _cve_metrics(cve: dict[str, Any]) -> dict[str, int]:
    """CVE counters by severity for the dashboard."""
    cve_sum = cve.get("summary") or {}
    return {
        "cve_critical": _int(cve_sum.get("critical", 0)),
        "cve_high": _int(cve_sum.get("high", 0)),
        "cve_total": _int(cve_sum.get("total_vulnerabilities", cve_sum.get("total", 0))),
    }


def _compliance_metrics(compliance: dict[str, Any]) -> dict[str, Any]:
    """Compliance Readiness (support overall_readiness_pct/pass_count + legacy keys)."""
    comp_sum = compliance.get("summary") or {}
    raw_comp_score = comp_sum.get(
        "overall_readiness_pct",
        comp_sum.get("readiness_pct", comp_sum.get("overall_score", 0.0)),
    )
    return {
        "compliance_score": round(float(raw_comp_score or 0.0), 1),
        "controls_passed": _int(comp_sum.get("pass_count", comp_sum.get("passed", 0))),
        "controls_total": _int(comp_sum.get("total_controls", comp_sum.get("total", 0))),
    }


def _git_metrics(git_dag: dict[str, Any]) -> dict[str, int]:
    """Git counters (worktrees, PRs, stacked chains, workflows) for the dashboard."""
    git_sum = git_dag.get("summary") or {}
    return {
        "active_worktrees": _int(git_sum.get("total_worktrees", 0)),
        "dirty_worktrees": _int(git_sum.get("dirty_worktrees", 0)),
        "stale_worktrees": _int(git_sum.get("stale_worktrees", 0)),
        "open_prs": _int(git_sum.get("open_prs_count", 0)),
        "stacked_chains": _int(git_sum.get("stacked_chains_count", 0)),
        "workflows_count": _int(git_sum.get("workflows_count", 0)),
    }


def _adr_metrics(adr_graph: dict[str, Any]) -> dict[str, int]:
    """ADR counters for the dashboard."""
    adr_sum = adr_graph.get("summary") or {}
    return {
        "total_adrs": _int(adr_sum.get("total_adrs", adr_graph.get("total_adrs", 0))),
        "proposed_adrs": _int(adr_sum.get("proposed_count", 0)),
        "total_runbooks": _int(adr_sum.get("total_runbooks", 0)),
    }


def _ai_metrics(ai_reg: dict[str, Any]) -> dict[str, int]:
    """AI counters (SDKs, models, guardrail findings) for the dashboard."""
    ai_sum = ai_reg.get("summary") or {}
    return {
        "ai_sdks": len(ai_sum.get("sdks_detected") or {}) if isinstance(ai_sum.get("sdks_detected"), dict) else 0,
        "ai_guardrails": _int(ai_sum.get("guardrail_findings_count", 0)),
        "ai_prompts": _int(ai_sum.get("prompts_cataloged", 0)),
    }


def _codescene_metrics(health: dict[str, Any]) -> dict[str, Any]:
    """CodeScene & Fitness Gate (ADR-083 Sprint 3)."""
    git_crime = health.get("git_crime_scene") or {}
    hotspots_list = git_crime.get("hotspots") or []
    fitness_gate = health.get("fitness_gate") or {}
    return {
        "git_crime": git_crime,
        "hotspots_list": hotspots_list,
        "hidden_tc_list": git_crime.get("hidden_temporal_coupling") or [],
        "max_codescene_risk": float(git_crime.get("max_codescene_risk", 0.0) or 0.0),
        "top_cs_hotspots": git_crime.get("top_codescene_hotspots") or hotspots_list[:5],
        "fitness_gate": fitness_gate,
        "fg_available": bool(fitness_gate.get("available")),
        "fg_violations": _int(fitness_gate.get("violations_count", 0)),
        "fg_errors": _int(fitness_gate.get("errors_count", 0)),
        "fg_passed": bool(fitness_gate.get("passed", True)),
    }


def _graph_scale(graph: dict[str, Any]) -> dict[str, int]:
    """Node and edge totals of the knowledge graph."""
    return {
        "total_nodes": len(graph.get("nodes") or []) if isinstance(graph.get("nodes"), list) else 0,
        "total_edges": len(graph.get("edges") or graph.get("links") or [])
        if isinstance(graph.get("edges") or graph.get("links"), list)
        else 0,
    }


def _collect_metrics(data_dir: Path) -> dict[str, Any]:
    """Phase 1: load every artifact and flatten the numbers the report needs."""
    health = _load_json_safe(data_dir / "arch-health.json")
    h_sum = health.get("summary") or {}
    runtime = _runtime_metrics(health, h_sum)
    m: dict[str, Any] = {
        "health": health,
        "health_score": _int(h_sum.get("health_score", 0)),
        "grade": str(h_sum.get("grade", "N/A")),
        "cycle_count": _int(h_sum.get("cycle_count", 0)),
        "orphan_count": _int(h_sum.get("orphan_count", 0)),
        "dead_code_count": _dead_code_count(runtime["hv4"], data_dir),
        "ai_ready": True,  # OSS MCP + CodeMode + Mission Pack always available
    }
    m.update({k: v for k, v in runtime.items() if k != "hv4"})
    m.update(_cve_metrics(_load_json_safe(data_dir / "cve-report.json")))
    m.update(_compliance_metrics(_load_json_safe(data_dir / "compliance-evidence.json")))
    m.update(_git_metrics(_load_json_safe(data_dir / "git-dag.json")))
    m.update(_adr_metrics(_load_json_safe(data_dir / "adr-graph.json")))
    m.update(_ai_metrics(_load_json_safe(data_dir / "ai-registry.json")))
    m.update(_codescene_metrics(health))
    m.update(_graph_scale(_load_json_safe(data_dir / "graph.json")))
    return m


def _build_kpis(m: dict[str, Any]) -> dict[str, Any]:
    """Headline KPI block of the mission-control report."""
    return {
        "health_score": m["health_score"],
        "grade": m["grade"],
        "cycle_count": m["cycle_count"],
        "orphan_count": m["orphan_count"],
        "runtime_bugs_count": m["runtime_bugs_count"],
        "critical_findings": m["critical_findings"],
        "codescene_hotspots_count": len(m["hotspots_list"]),
        "max_codescene_risk": m["max_codescene_risk"],
        "hidden_temporal_coupling_count": len(m["hidden_tc_list"]),
        "fitness_gate_passed": m["fg_passed"],
        "fitness_gate_violations": m["fg_violations"],
        "cve_total": m["cve_total"],
        "cve_critical_high": m["cve_critical"] + m["cve_high"],
        "dead_code_count": m["dead_code_count"],
        "compliance_score": m["compliance_score"],
        "controls_passed": m["controls_passed"],
        "controls_total": m["controls_total"],
        "active_worktrees": m["active_worktrees"],
        "dirty_worktrees": m["dirty_worktrees"],
        "stale_worktrees": m["stale_worktrees"],
        "open_prs": m["open_prs"],
        "stacked_chains": m["stacked_chains"],
        "workflows_count": m["workflows_count"],
        "total_adrs": m["total_adrs"],
        "proposed_adrs": m["proposed_adrs"],
        "total_runbooks": m["total_runbooks"],
        "ai_sdks": m["ai_sdks"],
        "ai_prompts": m["ai_prompts"],
        "ai_guardrails": m["ai_guardrails"],
        "ai_readiness": "READY" if m["ai_ready"] else "OFFLINE",
        "total_nodes": m["total_nodes"],
        "total_edges": m["total_edges"],
    }


def _runtime_status(m: dict[str, Any]) -> str:
    """Traffic-light status of the runtime-bug metrics."""
    return "red" if m["critical_findings"] > 0 else ("amber" if m["runtime_bugs_count"] > 5 else "green")


def _cve_status(m: dict[str, Any]) -> str:
    """Traffic-light status of the CVE metrics."""
    return "red" if m["cve_critical"] > 0 else ("amber" if m["cve_high"] > 0 else "green")


def _git_status(m: dict[str, Any]) -> str:
    """Traffic-light status of the git metrics (red on conflicts, amber on dirty or stale worktrees)."""
    if m["stale_worktrees"] > 15:
        return "red"
    return "amber" if m["dirty_worktrees"] > 0 or m["stale_worktrees"] > 5 else "green"


def _build_subsystems(m: dict[str, Any]) -> list[dict[str, Any]]:
    """6 Subsystem Traffic-Light Matrix."""
    health, health_score, grade = m["health"], m["health_score"], m["grade"]
    controls_total = m["controls_total"]
    return [
        {
            "id": "architecture",
            "title": "Architecture & Health",
            "status": _status_from_score(health_score, 80, 60) if health else "amber",
            "metric": f"{health_score}/100 ({grade})" if health else "Not scanned",
            "detail": f"{m['cycle_count']} cycles · {m['orphan_count']} orphans · {m['dead_code_count']} dead symbols",
            "view": "arch-health",
        },
        {
            "id": "runtime_bugs",
            "title": "Runtime Bugs & SRE",
            "status": _runtime_status(m),
            "metric": f"{m['runtime_bugs_count']} findings",
            "detail": f"{m['critical_findings']} CRITICAL · {m['sre_count']} SRE · {m['owasp_count']} OWASP",
            "view": "arch-health",
        },
        {
            "id": "ci_cve",
            "title": "CI/CD & CVE Supply Chain",
            "status": _cve_status(m),
            "metric": f"{m['cve_total']} CVEs",
            "detail": f"{m['cve_critical']} critical · {m['cve_high']} high · {m['workflows_count']} CI workflows",
            "view": "iac-topology",
        },
        {
            "id": "compliance",
            "title": "Compliance Readiness",
            "status": _status_from_score(m["compliance_score"], 80, 50) if controls_total > 0 else "amber",
            "metric": f"{m['compliance_score']}%" if controls_total > 0 else "N/A",
            "detail": f"{m['controls_passed']}/{controls_total} controls verified (SOC2 / ISO / EU AI)",
            "view": "arch-health",
        },
        {
            "id": "git_worktrees",
            "title": "Git, Worktrees & PR DAG",
            "status": _git_status(m),
            "metric": f"{m['open_prs']} PRs · {m['active_worktrees']} WTs",
            "detail": f"{m['stacked_chains']} stacked chains · {m['dirty_worktrees']} dirty · {m['stale_worktrees']} stale",
            "view": "git-pr-dag",
        },
        {
            "id": "adr_ai_ops",
            "title": "ADR, Runbooks & AI Copilot",
            "status": "amber" if m["ai_guardrails"] > 0 else "green",
            "metric": f"{m['total_adrs']} ADRs · {m['total_runbooks']} Runbooks",
            "detail": f"{m['proposed_adrs']} proposed · {m['ai_sdks']} AI SDKs · {m['ai_guardrails']} guardrail alerts",
            "view": "adr-runbook-hub",
        },
    ]


# Prioritized Anomaly & Action Feed rules, evaluated in order:
# (predicate, severity, category, title(m), detail(m), view, action_label)
_AnomalyRule = tuple[
    Callable[[dict[str, Any]], bool],
    str,
    str,
    Callable[[dict[str, Any]], str],
    Callable[[dict[str, Any]], str],
    str,
    str,
]

_ANOMALY_RULES: list[_AnomalyRule] = [
    (
        lambda m: m["cve_critical"] > 0,
        "P0",
        "Security",
        lambda m: f"{m['cve_critical']} Critical CVE vulnerabilities detected",
        lambda m: "Upgrade affected dependencies and re-run SBOM / CVE audit.",
        "stack-ecosystem",
        "Inspect SBOM & CVEs",
    ),
    (
        lambda m: m["critical_findings"] > 0,
        "P0",
        "Runtime",
        lambda m: f"{m['critical_findings']} CRITICAL runtime/security findings",
        lambda m: "Review Health Engine 4.0 report and resolve high-severity defects before release.",
        "arch-health",
        "Open Health Audit",
    ),
    (
        lambda m: bool(m["health"]) and m["health_score"] < 70,
        "P1",
        "Architecture",
        lambda m: f"Architecture Health Score below target ({m['health_score']}/100)",
        lambda m: f"Detected {m['cycle_count']} dependency cycles and {m['orphan_count']} orphan modules.",
        "arch-health",
        "Analyze Architecture",
    ),
    (
        lambda m: m["stale_worktrees"] > 10,
        "P1",
        "Git Hygiene",
        lambda m: f"{m['stale_worktrees']} stale Git worktrees detected (total: {m['active_worktrees']})",
        lambda m: "Prune merged or abandoned worktrees to prevent drift and disk bloat.",
        "git-pr-dag",
        "Open Worktree Matrix",
    ),
    (
        lambda m: m["stacked_chains"] > 0,
        "P2",
        "PR Stack",
        lambda m: f"{m['stacked_chains']} stacked PR chain(s) awaiting ordered merge",
        lambda m: "Follow the topological Merge Order in Git & PR DAG to avoid rebase conflicts.",
        "git-pr-dag",
        "View Merge Order",
    ),
    (
        lambda m: m["ai_guardrails"] > 0,
        "P1",
        "LLMOps",
        lambda m: f"{m['ai_guardrails']} AI/LLM guardrail or prompt-injection risk(s)",
        lambda m: "Review AI Registry findings and enforce strict prompt sanitization.",
        "ai-registry",
        "Inspect AI Registry",
    ),
    (
        lambda m: m["proposed_adrs"] > 0,
        "P2",
        "Governance",
        lambda m: f"{m['proposed_adrs']} ADR(s) still in Proposed/Draft status",
        lambda m: "Review pending Architecture Decision Records in the ADR & Runbook Hub.",
        "adr-runbook-hub",
        "Open ADR Hub",
    ),
    (
        lambda m: m["fg_available"] and not m["fg_passed"],
        "P0",
        "Fitness Gate",
        lambda m: f".arch-rules.json Fitness Gate failed ({m['fg_errors']} ERROR violation(s))",
        lambda m: "Resolve forbidden architectural boundary imports before merging.",
        "arch-health",
        "Inspect Fitness Gate",
    ),
    (
        lambda m: len(m["hidden_tc_list"]) >= 5,
        "P2",
        "CodeScene",
        lambda m: f"{len(m['hidden_tc_list'])} Hidden Temporal Coupling pairs (no direct import)",
        lambda m: "Files co-changing >=3x in 90d without a direct import edge indicate implicit coupling.",
        "arch-health",
        "Inspect CodeScene",
    ),
]


def _hub_anomalies(hub_summary: dict[str, Any] | None) -> list[dict[str, str]]:
    """Anomaly entries derived from the hub (multi-repo) summary."""
    if not (hub_summary and isinstance(hub_summary.get("anomalies"), list)):
        return []
    return [
        {
            "severity": str(item.get("severity", "P2")),
            "category": str(item.get("category", "Hub")),
            "title": str(item.get("title", "")),
            "detail": str(item.get("detail", "")),
            "view": str(item.get("view", "mission-control")),
            "action_label": str(item.get("action_label", "Inspect")),
        }
        for item in hub_summary["anomalies"]
        if isinstance(item, dict)
    ]


def _build_anomalies(m: dict[str, Any], hub_summary: dict[str, Any] | None) -> list[dict[str, str]]:
    """Anomaly list (severity, category, message) for the dashboard."""
    anomalies: list[dict[str, str]] = [
        {
            "severity": severity,
            "category": category,
            "title": title(m),
            "detail": detail(m),
            "view": view,
            "action_label": action_label,
        }
        for predicate, severity, category, title, detail, view, action_label in _ANOMALY_RULES
        if predicate(m)
    ]
    anomalies.extend(_hub_anomalies(hub_summary))
    sev_rank = {"P0": 0, "P1": 1, "P2": 2}
    anomalies.sort(key=lambda a: sev_rank.get(a.get("severity", "P2"), 9))
    return anomalies


def _build_quick_jumps(m: dict[str, Any]) -> list[dict[str, str]]:
    """Quick-jump links to the most relevant portal views."""
    return [
        {
            "id": "git-pr-dag",
            "title": "Git & Stacked-PR DAG",
            "desc": f"{m['open_prs']} PRs · {m['active_worktrees']} worktrees",
            "icon": "🌿",
        },
        {
            "id": "adr-runbook-hub",
            "title": "ADR & Runbook Hub",
            "desc": f"{m['total_adrs']} ADRs · {m['total_runbooks']} runbooks",
            "icon": "📘",
        },
        {
            "id": "ai-mission-launcher",
            "title": "AI Mission Launcher",
            "desc": "Mission Pack & CodeMode Workbench",
            "icon": "🚀",
        },
        {
            "id": "arch-health",
            "title": "Health & Audit 4.0",
            "desc": f"Score {m['health_score']}/100 ({m['grade']})",
            "icon": "🩺",
        },
        {
            "id": "graph-studio",
            "title": "Graph Studio",
            "desc": f"{m['total_nodes']} nodes · {m['total_edges']} edges",
            "icon": "🕸️",
        },
        {"id": "api-catalog", "title": "API Catalog", "desc": "HTTP/WS endpoints & OpenAPI", "icon": "🔌"},
        {
            "id": "iac-topology",
            "title": "IaC & CI/CD",
            "desc": f"{m['workflows_count']} workflows · infra map",
            "icon": "🐳",
        },
        {
            "id": "ai-registry",
            "title": "AI / LLM Registry",
            "desc": f"{m['ai_sdks']} SDKs · {m['ai_prompts']} prompts",
            "icon": "🤖",
        },
    ]


def generate_mission_control(
    project_dir: Path,
    data_dir: Path,
    *,
    hub_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Aggregate all OSS portal telemetry into an executive Mission Control payload."""
    project_dir = Path(project_dir).resolve()
    data_dir = Path(data_dir)
    generated_at = datetime.now(tz=timezone.utc).isoformat()

    m = _collect_metrics(data_dir)
    fitness_gate = m["fitness_gate"]
    git_crime = m["git_crime"]
    hotspots_list = m["hotspots_list"]
    hidden_tc_list = m["hidden_tc_list"]

    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "generated_at": generated_at,
        "project_name": project_dir.name,
        "kpis": _build_kpis(m),
        "codescene_summary": {
            "available": bool(git_crime.get("available")),
            "hotspots_count": len(hotspots_list),
            "max_codescene_risk": m["max_codescene_risk"],
            "top_hotspots": m["top_cs_hotspots"][:5],
            "hidden_temporal_coupling_count": len(hidden_tc_list),
            "top_hidden_coupling": hidden_tc_list[:5],
        },
        "fitness_gate": {
            "available": m["fg_available"],
            "rules_count": int(fitness_gate.get("rules_count", 0) or 0),
            "violations_count": m["fg_violations"],
            "errors_count": m["fg_errors"],
            "passed": m["fg_passed"],
        },
        "subsystems": _build_subsystems(m),
        "anomalies": _build_anomalies(m, hub_summary),
        "quick_jumps": _build_quick_jumps(m),
        "hub_extension": hub_summary,
    }

    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "mission-control.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    (data_dir / "mission_control.js").write_text(
        f"window.MISSION_CONTROL = {json.dumps(payload, ensure_ascii=False)};\n",
        encoding="utf-8",
    )

    return payload
