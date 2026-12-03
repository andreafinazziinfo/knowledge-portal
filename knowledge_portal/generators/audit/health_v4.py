"""Health Engine 4.0 orchestrator (ADR-075): aggregates per-file and project-level checks."""

from __future__ import annotations

import json
import math
import os
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any

from knowledge_portal.generators.audit._common import _IGNORE_DIRS, _domain_bucket, _is_generated_asset, _is_ignored_path, _is_test_rel, _resolve_test_domain
from knowledge_portal.generators.audit.clones import analyze_semantic_clones
from knowledge_portal.generators.audit.js_antipatterns import _scan_js_vue_antipatterns
from knowledge_portal.generators.audit.project_hygiene import _check_llms_txt_drift, _check_pyproject_and_lockfiles
from knowledge_portal.generators.audit.reliability import _scan_python_ast_v4


# ═══════════════════════════════════════════════════════════════════════════
# ADR-075 — Health Engine 4.0 (8 Zero-Dependency Python Stdlib Checks)
# ═══════════════════════════════════════════════════════════════════════════

_SECRET_REGEXES: list[tuple[str, re.Pattern[str], str]] = [
    ("AWS_ACCESS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "CRITICAL"),
    ("GITHUB_TOKEN", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{30,}\b"), "CRITICAL"),
    ("PRIVATE_KEY_PEM", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"), "CRITICAL"),
    ("HARDCODED_JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{18,}\.eyJ[A-Za-z0-9_-]{18,}\.[A-Za-z0-9_-]{10,}\b"), "HIGH"),
]


_VERIFY_FALSE_RE = re.compile(r"\bverify\s*=\s*False\b")


_CORS_WILDCARD_RE = re.compile(r"""allow_origins\s*=\s*\[\s*["']\*["']\s*\]|Access-Control-Allow-Origin["']?\s*[:,]\s*["']\*["']""", re.IGNORECASE)


_XSS_HTML_RE = re.compile(r"\b(?:v-html\s*=|dangerouslySetInnerHTML|\.innerHTML\s*=)")


_CONSOLE_LOG_RE = re.compile(r"\bconsole\.log\s*\(")


_PROBE_HEALTH_RE = re.compile(r"""["'](?:/api(?:/v\d+)?)?/healthz?["']""")


_PROBE_READY_RE = re.compile(r"""["'](?:/api(?:/v\d+)?)?/readyz?["']""")


_UNBOUNDED_SELECT_RE = re.compile(r"""["']\s*SELECT\s+(?!COUNT\s*\(|SUM\s*\(|MAX\s*\(|MIN\s*\(|AVG\s*\(|1\b)[^"'\n]{4,140}\bFROM\s+[a-zA-Z_][a-zA-Z0-9_]*[^"'\n]*["']""", re.IGNORECASE)


_CLI_PATH_HINTS = ("cli", "script", "scripts/", "tools/", "manage.py", "__main__.py", "bin/")


def analyze_health_v4(
    project_dir: Path,
    data_dir: Path | None = None,
    complexity: dict[str, Any] | None = None,
    git_crime_scene: dict[str, Any] | None = None,
    coverage: dict[str, Any] | None = None,
    max_files: int = 2500,
) -> dict[str, Any]:
    """ADR-075 Health Engine 4.0: 8 zero-dependency Python stdlib checks in a single pass."""
    project_dir = Path(project_dir).resolve()

    owasp_findings: list[dict[str, Any]] = []
    silent_except: list[dict[str, Any]] = []
    missing_timeout: list[dict[str, Any]] = []
    async_blocking: list[dict[str, Any]] = []
    obs_samples: list[dict[str, Any]] = []
    probe_files: list[str] = []
    has_health_probe = False
    has_ready_probe = False
    n_plus_one: list[dict[str, Any]] = []
    unbounded_selects: list[dict[str, Any]] = []
    unprotected_routes: list[dict[str, Any]] = []
    missing_resp_model: list[dict[str, Any]] = []
    test_smells: list[dict[str, Any]] = []
    context_bombs: list[dict[str, Any]] = []
    py_runtime_v2: list[dict[str, Any]] = []
    fe_runtime_bugs: list[dict[str, Any]] = []
    prod_by_domain: Counter[str] = Counter()
    test_by_domain: Counter[str] = Counter()
    test_file_rels: list[str] = []
    counters: Counter[str] = Counter()

    # Load DB schema table names (if available) to check unreferenced tables in the same walk
    schema_tables: list[str] = []
    referenced_tables: set[str] = set()
    if data_dir is not None:
        schema_file = Path(data_dir) / "db-schema.json"
        if schema_file.is_file():
            try:
                sc = json.loads(schema_file.read_text(encoding="utf-8"))
                schema_tables = [
                    str(t.get("name", ""))
                    for t in (sc.get("tables") or [])
                    if isinstance(t, dict) and t.get("name")
                ]
            except Exception:
                schema_tables = []

    scanned = 0
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = [d for d in dirs if d not in _IGNORE_DIRS and not d.startswith(".")]
        for fname in files:
            if scanned >= max_files:
                break
            ext = os.path.splitext(fname)[1].lower()
            if ext not in (".py", ".ts", ".tsx", ".js", ".jsx", ".vue", ".sql"):
                continue
            if _is_generated_asset(fname):
                continue
            fpath = Path(root) / fname
            rel = str(fpath.relative_to(project_dir)).replace("\\", "/")
            if _is_ignored_path(rel):
                continue
            try:
                size_bytes = fpath.stat().st_size
            except OSError:
                continue
            if size_bytes > 500_000:
                continue
            scanned += 1

            is_test = _is_test_rel(rel)
            is_cli = any(h in rel.lower() for h in _CLI_PATH_HINTS)
            if ext != ".sql":
                if is_test:
                    test_file_rels.append(rel)
                else:
                    prod_by_domain[_domain_bucket(rel)] += 1

            try:
                src = fpath.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue

            loc = max(1, src.count("\n") + 1)
            size_kb = round(size_bytes / 1024.0, 1)
            if not is_test and ext != ".sql" and (loc > 800 or size_kb > 30.0):
                context_bombs.append({"path": rel, "loc": loc, "size_kb": size_kb})

            # Track referenced DB tables in production code
            if schema_tables and not is_test:
                for tname in schema_tables:
                    if tname not in referenced_tables and tname in src:
                        referenced_tables.add(tname)

            # Probes check
            if not is_test and ext in (".py", ".ts", ".js"):
                if _PROBE_HEALTH_RE.search(src):
                    has_health_probe = True
                    if rel not in probe_files and len(probe_files) < 10:
                        probe_files.append(rel)
                if _PROBE_READY_RE.search(src):
                    has_ready_probe = True
                    if rel not in probe_files and len(probe_files) < 10:
                        probe_files.append(rel)

            # Line-level security / observability / unbounded SELECT (non-test code)
            if not is_test:
                for lineno, line in enumerate(src.splitlines(), 1):
                    s = line.strip()
                    if not s or s.startswith(("#", "//", "*")) or "nosec" in s:
                        continue
                    for rule_name, rx, sev in _SECRET_REGEXES:
                        if rx.search(s):
                            owasp_findings.append({"severity": sev, "rule": rule_name, "path": rel, "line": lineno, "detail": f"Potential {rule_name} literal detected."})
                            break
                    if _VERIFY_FALSE_RE.search(s):
                        owasp_findings.append({"severity": "HIGH", "rule": "TLS_VERIFY_FALSE", "path": rel, "line": lineno, "detail": "TLS certificate verification disabled (`verify=False`)."})
                    if _CORS_WILDCARD_RE.search(s):
                        owasp_findings.append({"severity": "MEDIUM", "rule": "CORS_WILDCARD", "path": rel, "line": lineno, "detail": "Permissive CORS wildcard (`*`) configured."})
                    if ext in (".ts", ".tsx", ".js", ".jsx", ".vue") and _XSS_HTML_RE.search(s):
                        owasp_findings.append({"severity": "HIGH", "rule": "XSS_UNSAFE_HTML", "path": rel, "line": lineno, "detail": "Unsafe HTML injection sink (`v-html` / `innerHTML`)."})
                    if ext in (".ts", ".tsx", ".js", ".jsx", ".vue") and not is_cli and _CONSOLE_LOG_RE.search(s):
                        counters["prod_console_log_count"] += 1
                        if len(obs_samples) < 20:
                            obs_samples.append({"kind": "console.log()", "path": rel, "line": lineno})
                    if ext in (".py", ".ts", ".js"):
                        m_sel = _UNBOUNDED_SELECT_RE.search(s)
                        if m_sel:
                            frag = m_sel.group(0).upper()
                            if "LIMIT" not in frag and "WHERE" not in frag:
                                unbounded_selects.append({"path": rel, "line": lineno, "snippet": m_sel.group(0)[:85]})

            # Single-pass Python AST checks
            if ext == ".py":
                _scan_python_ast_v4(
                    rel=rel,
                    src=src,
                    is_test=is_test,
                    is_cli=is_cli,
                    owasp_findings=owasp_findings,
                    silent_except=silent_except,
                    missing_timeout=missing_timeout,
                    async_blocking=async_blocking,
                    obs_samples=obs_samples,
                    n_plus_one=n_plus_one,
                    unprotected_routes=unprotected_routes,
                    missing_resp_model=missing_resp_model,
                    test_smells=test_smells,
                    counters=counters,
                    py_runtime_v2=py_runtime_v2,
                )
            elif not is_test and ext in (".ts", ".tsx", ".js", ".jsx", ".vue"):
                fe_runtime_bugs.extend(_scan_js_vue_antipatterns(rel, src, ext))

    # Check #1: CodeScene Risk Matrix cross-join (Churn x McCabe x Low Coverage)
    comp_map: dict[str, dict[str, Any]] = {}
    for f in (complexity or {}).get("top_complex_files") or []:
        if isinstance(f, dict) and f.get("path"):
            comp_map[str(f["path"])] = f
    cov_map: dict[str, float] = {}
    for c in (coverage or {}).get("lowest_covered") or []:
        if isinstance(c, dict) and c.get("path"):
            cov_map[str(c["path"])] = float(c.get("coverage_pct", 0.0))
    default_cov = float((coverage or {}).get("overall_pct") or 50.0)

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
        top_risks.append({
            "path": p,
            "domain": dom,
            "commits": commits,
            "lines_churned": churn,
            "mccabe": mc,
            "coverage_pct": round(cov_pct, 1),
            "risk_score": risk_score,
        })
    top_risks.sort(key=lambda r: -float(r["risk_score"]))

    coupling_enriched: list[dict[str, Any]] = []
    for tc in (git_crime_scene or {}).get("temporal_coupling") or []:
        if isinstance(tc, dict):
            fa = str(tc.get("file_a", ""))
            fb = str(tc.get("file_b", ""))
            co = int(tc.get("co_changes", 0))
            denom = max(1, min(hotspot_commits.get(fa, co), hotspot_commits.get(fb, co)))
            ratio = round(min(100.0, 100.0 * co / denom), 1)
            coupling_enriched.append({"file_a": fa, "file_b": fb, "co_changes": co, "coupling_ratio_pct": ratio})

    # Check #6: OpenAPI spec freshness
    openapi_info: dict[str, Any] = {"present": False, "path": None, "age_days": None}
    for cand_name in ("openapi.json", "openapi.yaml", "swagger.json", "backend/openapi.json", "docs/openapi.json"):
        cp = project_dir / cand_name
        if cp.is_file():
            age_d = round(max(0.0, (time.time() - cp.stat().st_mtime) / 86400.0), 1)
            openapi_info = {"present": True, "path": cand_name, "age_days": age_d}
            break

    # Check #7: Per-domain test-to-code ratio (ADR-080 P0.1: map centralized tests to real prod domains)
    prod_domain_set = set(prod_by_domain.keys())
    for trel in test_file_rels:
        resolved_dom = _resolve_test_domain(trel, prod_domain_set)
        test_by_domain[resolved_dom] += 1

    all_doms = sorted(set(prod_by_domain.keys()) | set(test_by_domain.keys()))
    by_domain: list[dict[str, Any]] = []
    cov_by_dom = {
        str(c.get("domain")): c.get("coverage_pct")
        for c in ((coverage or {}).get("by_domain") or [])
        if isinstance(c, dict) and c.get("domain")
    }
    for d in all_doms:
        pf = prod_by_domain[d]
        tf = test_by_domain[d]
        if pf == 0 and tf == 0:
            continue
        rp = round(100.0 * tf / pf, 1) if pf > 0 else 100.0
        entry: dict[str, Any] = {"domain": d, "prod_files": pf, "test_files": tf, "ratio_pct": rp}
        if d in cov_by_dom:
            entry["coverage_pct"] = cov_by_dom[d]
        by_domain.append(entry)
    by_domain.sort(key=lambda x: (-x["prod_files"], x["ratio_pct"]))

    # Check #8: Supply chain + Context bombs + llms.txt drift
    sc_info = _check_pyproject_and_lockfiles(project_dir)
    context_bombs.sort(key=lambda b: (-int(b["loc"]), -float(b["size_kb"])))
    llms_drift = _check_llms_txt_drift(project_dir, data_dir)

    # OWASP severity counts
    sev_counts = Counter(f["severity"] for f in owasp_findings)
    sev_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    owasp_findings.sort(key=lambda f: (sev_order.get(f["severity"], 4), f["path"], f["line"]))

    # ADR-080 P0.2: Unified Runtime Bugs v2 (Python AST + JS/TS/Vue)
    all_runtime_v2 = py_runtime_v2 + fe_runtime_bugs
    all_runtime_v2.sort(key=lambda f: (sev_order.get(str(f.get("severity", "MEDIUM")), 4), str(f.get("path", "")), int(f.get("line", 1))))
    rt_sev = Counter(str(f.get("severity", "MEDIUM")) for f in all_runtime_v2)
    rt_by_rule = dict(Counter(str(f.get("rule", "UNKNOWN")) for f in all_runtime_v2))
    fe_by_rule = dict(Counter(str(f.get("rule", "UNKNOWN")) for f in fe_runtime_bugs))
    fe_sev = Counter(str(f.get("severity", "MEDIUM")) for f in fe_runtime_bugs)

    mutable_defaults = [f for f in py_runtime_v2 if f["rule"] == "MUTABLE_DEFAULT_ARG"]
    unclosed_resources = [f for f in py_runtime_v2 if f["rule"] == "UNCLOSED_RESOURCE"]
    swallowed_exceptions = [f for f in py_runtime_v2 if f["rule"] == "SWALLOWED_EXCEPTION"]
    late_binding_closures = [f for f in py_runtime_v2 if f["rule"] == "LATE_BINDING_CLOSURE"]

    unreferenced_tables = sorted(t for t in schema_tables if t not in referenced_tables)

    severity_summary = [
        {"category": "OWASP", "critical": sev_counts["CRITICAL"], "high": sev_counts["HIGH"], "medium": sev_counts["MEDIUM"]},
        {"category": "Reliability", "critical": len(async_blocking), "high": len(missing_timeout) + len(swallowed_exceptions), "medium": len(silent_except) + len(mutable_defaults) + len(unclosed_resources) + len(late_binding_closures)},
        {"category": "Frontend Runtime", "critical": fe_sev["CRITICAL"], "high": fe_sev["HIGH"], "medium": fe_sev["MEDIUM"]},
        {"category": "DB & SQL", "critical": 0, "high": len(n_plus_one), "medium": len(unbounded_selects) + len(unreferenced_tables)},
        {"category": "API Contract", "critical": 0, "high": len(unprotected_routes), "medium": len(missing_resp_model)},
        {"category": "Observability", "critical": 0, "high": 0 if has_health_probe else 1, "medium": counters["prod_print_count"] + counters["prod_console_log_count"]},
        {"category": "Test Smells", "critical": 0, "high": sum(1 for s in test_smells if s["rule"] == "ASSERT_LESS_TEST"), "medium": sum(1 for s in test_smells if s["rule"] != "ASSERT_LESS_TEST")},
    ]

    hidden_tc = list((git_crime_scene or {}).get("hidden_temporal_coupling") or [])
    max_cs_risk = float((git_crime_scene or {}).get("max_codescene_risk") or (top_risks[0]["risk_score"] if top_risks else 0.0))

    return {
        "codescene_risk": {
            "top_risks": top_risks[:25],
            "temporal_coupling_enriched": coupling_enriched[:15],
            "hidden_temporal_coupling": hidden_tc[:15],
            "hidden_temporal_coupling_count": len(hidden_tc),
            "max_codescene_risk": max_cs_risk,
            "bus_factor_by_domain": sorted(bus_by_dom.values(), key=lambda b: -int(b["single_author_hotspots"]))[:12],
        },
        "owasp_audit": {
            "findings_count": len(owasp_findings),
            "by_severity": {"CRITICAL": sev_counts["CRITICAL"], "HIGH": sev_counts["HIGH"], "MEDIUM": sev_counts["MEDIUM"]},
            "findings": owasp_findings[:40],
        },
        "reliability_ast": {
            "total_issues": len(silent_except) + len(missing_timeout) + len(async_blocking) + len(mutable_defaults) + len(unclosed_resources) + len(swallowed_exceptions) + len(late_binding_closures),
            "silent_except_count": len(silent_except),
            "missing_timeout_count": len(missing_timeout),
            "async_blocking_count": len(async_blocking),
            "mutable_default_count": len(mutable_defaults),
            "unclosed_resource_count": len(unclosed_resources),
            "swallowed_exception_count": len(swallowed_exceptions),
            "late_binding_closure_count": len(late_binding_closures),
            "silent_except": silent_except[:25],
            "missing_timeout": missing_timeout[:25],
            "async_blocking": async_blocking[:25],
            "mutable_defaults": mutable_defaults[:25],
            "unclosed_resources": unclosed_resources[:25],
            "swallowed_exceptions": swallowed_exceptions[:25],
            "late_binding_closures": late_binding_closures[:25],
        },
        "frontend_runtime_bugs": {
            "total_issues": len(fe_runtime_bugs),
            "by_rule": fe_by_rule,
            "by_severity": {"CRITICAL": fe_sev["CRITICAL"], "HIGH": fe_sev["HIGH"], "MEDIUM": fe_sev["MEDIUM"]},
            "findings": fe_runtime_bugs[:60],
        },
        "runtime_bugs_v2": {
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
        },
        "observability": {
            "prod_print_count": counters["prod_print_count"],
            "prod_console_log_count": counters["prod_console_log_count"],
            "has_health_probe": has_health_probe,
            "has_ready_probe": has_ready_probe,
            "probe_files": probe_files,
            "samples": obs_samples[:20],
        },
        "db_governance": {
            "n_plus_one_count": len(n_plus_one),
            "n_plus_one_loops": n_plus_one[:25],
            "unbounded_select_count": len(unbounded_selects),
            "unbounded_selects": unbounded_selects[:20],
            "unreferenced_tables_count": len(unreferenced_tables),
            "unreferenced_tables": unreferenced_tables[:20],
        },
        "api_governance": {
            "mutating_routes_scanned": counters["mutating_routes_scanned"],
            "router_protected_count": counters["router_protected_routes"],
            "unprotected_count": len(unprotected_routes),
            "unprotected_mutating_routes": unprotected_routes[:25],
            "missing_response_model_count": len(missing_resp_model),
            "missing_response_model": missing_resp_model[:25],
            "openapi_spec": openapi_info,
        },
        "test_quality": {
            "by_domain": by_domain[:20],
            "test_smells_count": len(test_smells),
            "test_smells": test_smells[:30],
        },
        "supply_chain_and_ai": {
            **sc_info,
            "context_bombs_count": len(context_bombs),
            "context_bombs": context_bombs[:20],
            "llms_txt_drift": llms_drift,
        },
        "semantic_clones": analyze_semantic_clones(project_dir),
        "severity_summary": severity_summary,
    }
