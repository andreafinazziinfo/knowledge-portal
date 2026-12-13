"""Health Engine 4.0 helpers: accumulator state, project-level checks and report-section builders."""

from __future__ import annotations

import math
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from knowledge_portal.generators.audit._common import _domain_bucket, _resolve_test_domain

_SEV_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


@dataclass
class _Accumulators:
    """Mutable per-run state shared by the file walk and the AST/JS scanners."""

    owasp_findings: list[dict[str, Any]] = field(default_factory=list)
    silent_except: list[dict[str, Any]] = field(default_factory=list)
    missing_timeout: list[dict[str, Any]] = field(default_factory=list)
    async_blocking: list[dict[str, Any]] = field(default_factory=list)
    obs_samples: list[dict[str, Any]] = field(default_factory=list)
    probe_files: list[str] = field(default_factory=list)
    has_health_probe: bool = False
    has_ready_probe: bool = False
    n_plus_one: list[dict[str, Any]] = field(default_factory=list)
    unbounded_selects: list[dict[str, Any]] = field(default_factory=list)
    unprotected_routes: list[dict[str, Any]] = field(default_factory=list)
    missing_resp_model: list[dict[str, Any]] = field(default_factory=list)
    test_smells: list[dict[str, Any]] = field(default_factory=list)
    context_bombs: list[dict[str, Any]] = field(default_factory=list)
    py_runtime_v2: list[dict[str, Any]] = field(default_factory=list)
    fe_runtime_bugs: list[dict[str, Any]] = field(default_factory=list)
    prod_by_domain: Counter[str] = field(default_factory=Counter)
    test_by_domain: Counter[str] = field(default_factory=Counter)
    test_file_rels: list[str] = field(default_factory=list)
    counters: Counter[str] = field(default_factory=Counter)
    schema_tables: list[str] = field(default_factory=list)
    referenced_tables: set[str] = field(default_factory=set)


def _risk_lookup_maps(
    complexity: dict[str, Any] | None, coverage: dict[str, Any] | None
) -> tuple[dict[str, dict[str, Any]], dict[str, float], float]:
    """Return ``(complexity by path, coverage % by path, default coverage %)`` for the risk matrix."""
    comp_map: dict[str, dict[str, Any]] = {}
    for f in (complexity or {}).get("top_complex_files") or []:
        if isinstance(f, dict) and f.get("path"):
            comp_map[str(f["path"])] = f
    cov_map: dict[str, float] = {}
    for c in (coverage or {}).get("lowest_covered") or []:
        if isinstance(c, dict) and c.get("path"):
            cov_map[str(c["path"])] = float(c.get("coverage_pct", 0.0))
    default_cov = float((coverage or {}).get("overall_pct") or 50.0)
    return comp_map, cov_map, default_cov


def _enrich_temporal_coupling(
    git_crime_scene: dict[str, Any] | None, hotspot_commits: dict[str, int]
) -> list[dict[str, Any]]:
    """Temporal-coupling pairs with a coupling ratio relative to the commits of the less-changed file."""
    coupling_enriched: list[dict[str, Any]] = []
    for tc in (git_crime_scene or {}).get("temporal_coupling") or []:
        if isinstance(tc, dict):
            fa = str(tc.get("file_a", ""))
            fb = str(tc.get("file_b", ""))
            co = int(tc.get("co_changes", 0))
            denom = max(1, min(hotspot_commits.get(fa, co), hotspot_commits.get(fb, co)))
            ratio = round(min(100.0, 100.0 * co / denom), 1)
            coupling_enriched.append({"file_a": fa, "file_b": fb, "co_changes": co, "coupling_ratio_pct": ratio})
    return coupling_enriched


def _codescene_risk(
    complexity: dict[str, Any] | None,
    git_crime_scene: dict[str, Any] | None,
    coverage: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Check #1: CodeScene risk matrix (churn x McCabe x low coverage) + enriched temporal coupling."""
    comp_map, cov_map, default_cov = _risk_lookup_maps(complexity, coverage)

    hotspot_commits: dict[str, int] = {}
    top_risks: list[dict[str, Any]] = []
    bus_by_dom: dict[str, dict[str, Any]] = {}
    for h in (git_crime_scene or {}).get("hotspots") or []:
        if not isinstance(h, dict) or not h.get("path"):
            continue
        p = str(h["path"])
        commits = int(h.get("commits", 0))
        churn = int(h.get("lines_churned", 0))
        authors = int(h.get("authors", 1))
        hotspot_commits[p] = commits
        dom = _domain_bucket(p)
        if authors == 1 and commits >= 3:
            b = bus_by_dom.setdefault(dom, {"domain": dom, "single_author_hotspots": 0, "max_commits": 0})
            b["single_author_hotspots"] += 1
            b["max_commits"] = max(b["max_commits"], commits)
        mc = int(comp_map.get(p, {}).get("mccabe", 10))
        cov_pct = cov_map.get(p, default_cov)
        cov_factor = 1.0 - (min(100.0, max(0.0, cov_pct)) / 100.0) * 0.7
        risk_score = round(commits * math.log1p(churn) * (max(1, mc) / 10.0) * cov_factor, 1)
        top_risks.append(
            {
                "path": p,
                "domain": dom,
                "commits": commits,
                "lines_churned": churn,
                "mccabe": mc,
                "coverage_pct": round(cov_pct, 1),
                "risk_score": risk_score,
            }
        )
    top_risks.sort(key=lambda r: -float(r["risk_score"]))

    return top_risks, _enrich_temporal_coupling(git_crime_scene, hotspot_commits), bus_by_dom


def _openapi_freshness(project_dir: Path) -> dict[str, Any]:
    """Check #6: OpenAPI spec freshness."""
    for cand_name in ("openapi.json", "openapi.yaml", "swagger.json", "backend/openapi.json", "docs/openapi.json"):
        cp = project_dir / cand_name
        if cp.is_file():
            age_d = round(max(0.0, (time.time() - cp.stat().st_mtime) / 86400.0), 1)
            return {"present": True, "path": cand_name, "age_days": age_d}
    return {"present": False, "path": None, "age_days": None}


def _test_ratio_by_domain(acc: _Accumulators, coverage: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Check #7: per-domain test-to-code ratio (ADR-080 P0.1: map centralized tests to real prod domains)."""
    prod_domain_set = set(acc.prod_by_domain.keys())
    for trel in acc.test_file_rels:
        resolved_dom = _resolve_test_domain(trel, prod_domain_set)
        acc.test_by_domain[resolved_dom] += 1

    all_doms = sorted(set(acc.prod_by_domain.keys()) | set(acc.test_by_domain.keys()))
    by_domain: list[dict[str, Any]] = []
    cov_by_dom = {
        str(c.get("domain")): c.get("coverage_pct")
        for c in ((coverage or {}).get("by_domain") or [])
        if isinstance(c, dict) and c.get("domain")
    }
    for d in all_doms:
        pf = acc.prod_by_domain[d]
        tf = acc.test_by_domain[d]
        if pf == 0 and tf == 0:
            continue
        rp = round(100.0 * tf / pf, 1) if pf > 0 else 100.0
        entry: dict[str, Any] = {"domain": d, "prod_files": pf, "test_files": tf, "ratio_pct": rp}
        if d in cov_by_dom:
            entry["coverage_pct"] = cov_by_dom[d]
        by_domain.append(entry)
    by_domain.sort(key=lambda x: (-x["prod_files"], x["ratio_pct"]))
    return by_domain


def _severity_summary(
    acc: _Accumulators,
    sev_counts: Counter[str],
    fe_sev: Counter[str],
    rule_groups: dict[str, list[dict[str, Any]]],
    unreferenced_tables: list[str],
) -> list[dict[str, Any]]:
    """Per-category critical/high/medium counts for the severity summary."""
    mutable_defaults = rule_groups["MUTABLE_DEFAULT_ARG"]
    unclosed_resources = rule_groups["UNCLOSED_RESOURCE"]
    swallowed_exceptions = rule_groups["SWALLOWED_EXCEPTION"]
    late_binding_closures = rule_groups["LATE_BINDING_CLOSURE"]
    counters = acc.counters
    test_smells = acc.test_smells
    return [
        {
            "category": "OWASP",
            "critical": sev_counts["CRITICAL"],
            "high": sev_counts["HIGH"],
            "medium": sev_counts["MEDIUM"],
        },
        {
            "category": "Reliability",
            "critical": len(acc.async_blocking),
            "high": len(acc.missing_timeout) + len(swallowed_exceptions),
            "medium": len(acc.silent_except)
            + len(mutable_defaults)
            + len(unclosed_resources)
            + len(late_binding_closures),
        },
        {
            "category": "Frontend Runtime",
            "critical": fe_sev["CRITICAL"],
            "high": fe_sev["HIGH"],
            "medium": fe_sev["MEDIUM"],
        },
        {
            "category": "DB & SQL",
            "critical": 0,
            "high": len(acc.n_plus_one),
            "medium": len(acc.unbounded_selects) + len(unreferenced_tables),
        },
        {
            "category": "API Contract",
            "critical": 0,
            "high": len(acc.unprotected_routes),
            "medium": len(acc.missing_resp_model),
        },
        {
            "category": "Observability",
            "critical": 0,
            "high": 0 if acc.has_health_probe else 1,
            "medium": counters["prod_print_count"] + counters["prod_console_log_count"],
        },
        {
            "category": "Test Smells",
            "critical": 0,
            "high": sum(1 for s in test_smells if s["rule"] == "ASSERT_LESS_TEST"),
            "medium": sum(1 for s in test_smells if s["rule"] != "ASSERT_LESS_TEST"),
        },
    ]


def _codescene_section(
    git_crime_scene: dict[str, Any] | None,
    top_risks: list[dict[str, Any]],
    coupling_enriched: list[dict[str, Any]],
    bus_by_dom: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """CodeScene-style risk section (hotspot risk scores, top risky files)."""
    hidden_tc = list((git_crime_scene or {}).get("hidden_temporal_coupling") or [])
    max_cs_risk = float(
        (git_crime_scene or {}).get("max_codescene_risk") or (top_risks[0]["risk_score"] if top_risks else 0.0)
    )
    return {
        "top_risks": top_risks[:25],
        "temporal_coupling_enriched": coupling_enriched[:15],
        "hidden_temporal_coupling": hidden_tc[:15],
        "hidden_temporal_coupling_count": len(hidden_tc),
        "max_codescene_risk": max_cs_risk,
        "bus_factor_by_domain": sorted(bus_by_dom.values(), key=lambda b: -int(b["single_author_hotspots"]))[:12],
    }


def _reliability_section(acc: _Accumulators, groups: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Reliability section: blocking async I/O, missing timeouts, silent excepts, mutable defaults, leaks."""
    mutable_defaults = groups["MUTABLE_DEFAULT_ARG"]
    unclosed_resources = groups["UNCLOSED_RESOURCE"]
    swallowed_exceptions = groups["SWALLOWED_EXCEPTION"]
    late_binding_closures = groups["LATE_BINDING_CLOSURE"]
    return {
        "total_issues": len(acc.silent_except)
        + len(acc.missing_timeout)
        + len(acc.async_blocking)
        + len(mutable_defaults)
        + len(unclosed_resources)
        + len(swallowed_exceptions)
        + len(late_binding_closures),
        "silent_except_count": len(acc.silent_except),
        "missing_timeout_count": len(acc.missing_timeout),
        "async_blocking_count": len(acc.async_blocking),
        "mutable_default_count": len(mutable_defaults),
        "unclosed_resource_count": len(unclosed_resources),
        "swallowed_exception_count": len(swallowed_exceptions),
        "late_binding_closure_count": len(late_binding_closures),
        "silent_except": acc.silent_except[:25],
        "missing_timeout": acc.missing_timeout[:25],
        "async_blocking": acc.async_blocking[:25],
        "mutable_defaults": mutable_defaults[:25],
        "unclosed_resources": unclosed_resources[:25],
        "swallowed_exceptions": swallowed_exceptions[:25],
        "late_binding_closures": late_binding_closures[:25],
    }


def _runtime_sections(acc: _Accumulators) -> tuple[dict[str, Any], dict[str, Any], Counter[str]]:
    """Unified Runtime Bugs v2 (ADR-080 P0.2): returns (frontend section, runtime_v2 section, fe severity counter)."""
    fe_runtime_bugs = acc.fe_runtime_bugs
    py_runtime_v2 = acc.py_runtime_v2
    all_runtime_v2 = py_runtime_v2 + fe_runtime_bugs
    all_runtime_v2.sort(
        key=lambda f: (
            _SEV_ORDER.get(str(f.get("severity", "MEDIUM")), 4),
            str(f.get("path", "")),
            int(f.get("line", 1)),
        )
    )
    rt_sev = Counter(str(f.get("severity", "MEDIUM")) for f in all_runtime_v2)
    rt_by_rule = dict(Counter(str(f.get("rule", "UNKNOWN")) for f in all_runtime_v2))
    fe_by_rule = dict(Counter(str(f.get("rule", "UNKNOWN")) for f in fe_runtime_bugs))
    fe_sev = Counter(str(f.get("severity", "MEDIUM")) for f in fe_runtime_bugs)
    frontend = {
        "total_issues": len(fe_runtime_bugs),
        "by_rule": fe_by_rule,
        "by_severity": {"CRITICAL": fe_sev["CRITICAL"], "HIGH": fe_sev["HIGH"], "MEDIUM": fe_sev["MEDIUM"]},
        "findings": fe_runtime_bugs[:60],
    }
    runtime_v2 = {
        "total_issues": len(all_runtime_v2),
        "python_count": len(py_runtime_v2),
        "frontend_count": len(fe_runtime_bugs),
        "by_rule": rt_by_rule,
        "by_severity": {
            "CRITICAL": rt_sev["CRITICAL"],
            "HIGH": rt_sev["HIGH"],
            "MEDIUM": rt_sev["MEDIUM"],
            "LOW": rt_sev["LOW"],
        },
        "findings": all_runtime_v2[:120],
    }
    return frontend, runtime_v2, fe_sev


def _observability_section(acc: _Accumulators) -> dict[str, Any]:
    """Observability section: print/console usage and health/readiness probe presence."""
    return {
        "prod_print_count": acc.counters["prod_print_count"],
        "prod_console_log_count": acc.counters["prod_console_log_count"],
        "has_health_probe": acc.has_health_probe,
        "has_ready_probe": acc.has_ready_probe,
        "probe_files": acc.probe_files,
        "samples": acc.obs_samples[:20],
    }


def _db_governance_section(acc: _Accumulators, unreferenced_tables: list[str]) -> dict[str, Any]:
    """DB governance section: N+1 loops, unbounded selects and unreferenced tables."""
    return {
        "n_plus_one_count": len(acc.n_plus_one),
        "n_plus_one_loops": acc.n_plus_one[:25],
        "unbounded_select_count": len(acc.unbounded_selects),
        "unbounded_selects": acc.unbounded_selects[:20],
        "unreferenced_tables_count": len(unreferenced_tables),
        "unreferenced_tables": unreferenced_tables[:20],
    }


def _api_governance_section(acc: _Accumulators, openapi_info: dict[str, Any]) -> dict[str, Any]:
    """API governance section: mutating routes, router-level protection, unprotected routes and OpenAPI info."""
    return {
        "mutating_routes_scanned": acc.counters["mutating_routes_scanned"],
        "router_protected_count": acc.counters["router_protected_routes"],
        "unprotected_count": len(acc.unprotected_routes),
        "unprotected_mutating_routes": acc.unprotected_routes[:25],
        "missing_response_model_count": len(acc.missing_resp_model),
        "missing_response_model": acc.missing_resp_model[:25],
        "openapi_spec": openapi_info,
    }
