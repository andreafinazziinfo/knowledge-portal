"""Tool-specific summary extractors, part A (audit/graph/catalog tools)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import Any


def _health_audit(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the health audit payload."""
    hv4 = data.get("health_v4") or {}
    fix_q = data.get("fix_queue") or []
    return {
        "_detail": "summary",
        "summary": data.get("summary") or {},
        "severity_summary": (hv4.get("severity_summary") or [])[:8],
        "top_fix_queue": [
            {
                "priority": f.get("priority"),
                "category": f.get("category"),
                "title": str(f.get("title", ""))[:90],
                "path": f.get("path", ""),
            }
            for f in fix_q[:5]
            if isinstance(f, dict)
        ],
        "cve_summary": (data.get("cve_report") or {}).get("summary") or {},
        "sarif_summary": (data.get("sarif_findings") or {}).get("summary") or {},
        "_drilldown_hint": "Pass detail='compact', section='fix_queue'|'cycles'|'god_files'|'health_v4' or detail='full'.",
    }


def _git_dag(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the git dag payload."""
    wts = data.get("worktrees") or []
    anoms = [w for w in wts if isinstance(w, dict) and w.get("status") not in ("clean", "main")]
    return {
        "_detail": "summary",
        "summary": data.get("summary") or {},
        "anomalous_worktrees": [
            {"branch": w.get("branch"), "status": w.get("status"), "dirty_files": w.get("dirty_files", 0)}
            for w in anoms[:6]
        ],
        "merge_order": (data.get("merge_order") or [])[:6],
        "_drilldown_hint": "Pass detail='compact', section='worktrees'|'branches'|'prs' for paginated list.",
    }


def _dead_code(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the dead code payload."""
    return {
        "_detail": "summary",
        "summary": data.get("summary") or {},
        "top_python_dead": [
            {"name": d.get("name"), "path": d.get("path"), "line": d.get("line")}
            for d in (data.get("python_dead_symbols") or [])[:5]
            if isinstance(d, dict)
        ],
        "top_js_unused": [
            {"name": d.get("name"), "path": d.get("path")}
            for d in (data.get("js_unused_exports") or [])[:5]
            if isinstance(d, dict)
        ],
        "top_vue_unused": [
            {"name": d.get("name"), "path": d.get("path")}
            for d in (data.get("vue_unused_components") or [])[:5]
            if isinstance(d, dict)
        ],
        "_drilldown_hint": "Pass detail='compact', path_prefix='backend/app/' or section='python_dead_symbols' for details.",
    }


def _adr_graph(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the adr graph payload."""
    nodes = data.get("nodes") or []
    by_status: Counter[str] = Counter()
    by_domain: Counter[str] = Counter()
    for n in nodes:
        if isinstance(n, dict):
            by_status[str(n.get("status") or "Unknown")] += 1
            by_domain[str(n.get("domain") or "General")] += 1
    return {
        "_detail": "summary",
        "total_adrs": data.get("total_adrs", len(nodes)),
        "by_status": dict(by_status),
        "by_domain": dict(by_domain.most_common(10)),
        "latest_adrs": [
            {
                "id": n.get("id"),
                "title": str(n.get("title", ""))[:70],
                "status": n.get("status"),
                "domain": n.get("domain"),
            }
            for n in nodes[-8:]
            if isinstance(n, dict)
        ],
        "runbooks_count": len(data.get("runbooks") or []),
        "_drilldown_hint": "Pass domain='...', status='Accepted', or detail='compact' to inspect ADR nodes & runbooks.",
    }


def _config_matrix(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the config matrix payload."""
    vars_list = data.get("variables") or []
    drifts = [v for v in vars_list if isinstance(v, dict) and v.get("status") != "OK"]
    return {
        "_detail": "summary",
        "summary": data.get("summary") or {"total_vars": len(vars_list), "drift_count": len(drifts)},
        "top_drift_variables": [
            {
                "name": v.get("name"),
                "status": v.get("status"),
                "in_code": v.get("in_code"),
                "in_example": v.get("in_example"),
            }
            for v in drifts[:8]
        ],
        "_drilldown_hint": "Pass drift_only=True, detail='compact', or path_prefix='...' for full variable matrix.",
    }


def _api_catalog(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the api catalog payload."""
    eps = data.get("endpoints") or []
    return {
        "_detail": "summary",
        "summary": data.get("summary") or {"total_endpoints": len(eps)},
        "tags": (data.get("tags") or [])[:15],
        "sample_endpoints": [
            {
                "method": e.get("method"),
                "path": e.get("path"),
                "handler": e.get("handler"),
                "auth": e.get("auth_required"),
            }
            for e in eps[:10]
            if isinstance(e, dict)
        ],
        "_drilldown_hint": "Pass query='<route-or-tag>' or detail='compact' to list matching endpoints.",
    }


def _db_schema(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the db schema payload."""
    tables = data.get("tables") or []
    return {
        "_detail": "summary",
        "filter": data.get("filter", ""),
        "count": data.get("count", len(tables)),
        "tables_index": [
            {
                "name": t.get("name"),
                "columns": len(t.get("columns") or []),
                "fks": len(t.get("foreign_keys") or []),
                "hypertable": bool(t.get("is_hypertable")),
            }
            for t in tables[:15]
            if isinstance(t, dict)
        ],
        "_drilldown_hint": "Pass table='<table_name>' or detail='compact' to inspect columns & foreign keys.",
    }


def _stack(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the stack payload."""
    items = data.get("items") or []
    return {
        "_detail": "summary",
        "query": data.get("query", ""),
        "summary": data.get("summary") or {},
        "count": data.get("count", len(items)),
        "top_items": [
            {"name": i.get("name"), "version": i.get("version"), "ecosystem": i.get("ecosystem") or i.get("category")}
            for i in items[:12]
            if isinstance(i, dict)
        ],
        "_drilldown_hint": "Pass query='<pkg>' or detail='compact' for full dependency inventory.",
    }


def _iac_topology(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the iac topology payload."""
    misconfigs = data.get("misconfigurations") or data.get("findings") or []
    return {
        "_detail": "summary",
        "summary": data.get("summary") or {},
        "top_misconfigurations": [
            {
                "severity": m.get("severity"),
                "rule": m.get("rule") or m.get("id"),
                "file": m.get("file") or m.get("path"),
                "message": str(m.get("message", ""))[:80],
            }
            for m in misconfigs[:6]
            if isinstance(m, dict)
        ],
        "_drilldown_hint": "Pass detail='compact', section='services'|'misconfigurations' for full IaC details.",
    }


def _ai_registry(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the ai registry payload."""
    findings = data.get("guardrail_findings") or data.get("findings") or []
    return {
        "_detail": "summary",
        "summary": data.get("summary") or {},
        "models": (data.get("models") or [])[:8],
        "top_guardrail_findings": [
            {"severity": f.get("severity"), "rule": f.get("rule"), "path": f.get("path")}
            for f in findings[:6]
            if isinstance(f, dict)
        ],
        "_drilldown_hint": "Pass detail='compact' to inspect LLM SDK calls, prompts, and guardrails.",
    }


def _call_chain(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the call chain payload."""
    if "matches" in data:
        return {
            "_detail": "summary",
            "query": data.get("query", ""),
            "count": data.get("count", 0),
            "matches": [
                {
                    "id": m.get("id"),
                    "signature": str(m.get("signature", ""))[:80],
                    "callees_count": len(m.get("callees") or []),
                    "db_tables": (m.get("db_tables") or [])[:4],
                }
                for m in (data.get("matches") or [])[:8]
                if isinstance(m, dict)
            ],
            "_drilldown_hint": "Pass detail='compact' or detail='full' for full callees list.",
        }
    return {
        "_detail": "summary",
        "summary": data.get("summary") or {},
        "top_chains": [
            {
                "entry": c.get("entry") or c.get("route") or c.get("id"),
                "method": c.get("method"),
                "steps_count": len(c.get("steps") or c.get("chain") or []),
                "db_tables": (c.get("db_tables") or [])[:4],
            }
            if isinstance(c, dict)
            else c
            for c in (data.get("chains") or [])[:6]
        ],
        "_drilldown_hint": "Pass symbol='<name>' or detail='compact' to trace a specific symbol.",
    }


def _deep_audit(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the deep audit payload."""
    dc = data.get("dead_code_symbols") or {}
    qt = data.get("quality_telemetry") or {}
    ms = data.get("migration_sre") or {}
    fh = data.get("frontend_hygiene") or {}
    sc = data.get("semantic_clones") or {}
    return {
        "_detail": "summary",
        "dead_code": dc.get("summary") or {},
        "quality_telemetry": qt.get("summary") or {},
        "migration_safety": (ms.get("migration_safety") or {}).get("by_severity") or {},
        "sre_score_pct": (ms.get("sre_resilience") or {}).get("score_pct"),
        "frontend_hygiene": fh.get("summary") or {},
        "semantic_clones": {
            "clone_groups": sc.get("clone_groups_count", 0),
            "duplicated_fns": sc.get("duplicated_functions_count", 0),
        },
        "_drilldown_hint": "Pass detail='compact', section='dead_code_symbols'|'quality_telemetry'|'migration_sre'|'frontend_hygiene'|'semantic_clones'.",
    }


def _mission_control(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the mission control payload."""
    return {
        "_detail": "summary",
        "kpis": data.get("kpis") or {},
        "subsystems": [
            {"id": s.get("id"), "status": s.get("status"), "metric": s.get("metric")}
            for s in (data.get("subsystems") or [])[:8]
            if isinstance(s, dict)
        ],
        "top_anomalies": [
            {"severity": a.get("severity"), "title": str(a.get("title", ""))[:80]}
            for a in (data.get("anomalies") or [])[:5]
            if isinstance(a, dict)
        ],
        "_drilldown_hint": "Pass detail='full' for full Mission Control bento payload.",
    }


def _sarif_findings(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the sarif findings payload."""
    findings = data.get("findings") or []
    return {
        "_detail": "summary",
        "summary": data.get("summary") or {},
        "top_findings": [
            {
                "tool": f.get("tool"),
                "severity": f.get("severity"),
                "rule_id": f.get("rule_id"),
                "path": f.get("path"),
                "line": f.get("line"),
            }
            for f in findings[:8]
            if isinstance(f, dict)
        ],
        "_drilldown_hint": "Pass tool='semgrep'|'gitleaks'|'trivy'|'codeql', severity='HIGH', or detail='compact' for more.",
    }


def _agent_instructions_audit(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the agent instructions audit payload."""
    return {
        "_detail": "summary",
        "summary": data.get("summary") or {},
        "files": [
            {
                "path": f.get("path"),
                "tokens": f.get("estimated_tokens"),
                "bloat": f.get("bloat_level"),
                "dead_paths": f.get("dead_paths_count"),
            }
            for f in (data.get("files") or [])[:8]
            if isinstance(f, dict)
        ],
        "sample_dead_paths": (data.get("dead_paths") or [])[:6],
        "contradictions": (data.get("contradictions") or [])[:3],
        "_drilldown_hint": "Pass detail='compact' or detail='full' for all dead paths, duplications, and suggestions.",
    }


_EXTRACTORS_A: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "portal_health_audit": _health_audit,
    "portal_git_dag": _git_dag,
    "portal_dead_code": _dead_code,
    "portal_adr_graph": _adr_graph,
    "portal_config_matrix": _config_matrix,
    "portal_api_catalog": _api_catalog,
    "portal_db_schema": _db_schema,
    "portal_stack": _stack,
    "portal_iac_topology": _iac_topology,
    "portal_ai_registry": _ai_registry,
    "portal_call_chain": _call_chain,
    "portal_deep_audit": _deep_audit,
    "portal_mission_control": _mission_control,
    "portal_sarif_findings": _sarif_findings,
    "portal_agent_instructions_audit": _agent_instructions_audit,
}


def summary_part_a(tool_name: str, data: dict[str, Any]) -> dict[str, Any] | None:
    """Return the summary for tools handled here, else None."""
    extractor = _EXTRACTORS_A.get(tool_name)
    return extractor(data) if extractor is not None else None
