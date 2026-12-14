"""Health Engine 4.0 orchestrator (ADR-075): aggregates per-file and project-level checks."""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.generators.audit._common import (
    _IGNORE_DIRS,
    _domain_bucket,
    _is_generated_asset,
    _is_ignored_path,
    _is_test_rel,
)
from knowledge_portal.core import prefetch
from knowledge_portal.generators.audit.clones import analyze_semantic_clones
from knowledge_portal.generators.audit.health_v4_sections import (
    _SEV_ORDER,
    _Accumulators,
    _api_governance_section,
    _codescene_risk,
    _codescene_section,
    _db_governance_section,
    _observability_section,
    _openapi_freshness,
    _reliability_section,
    _runtime_sections,
    _severity_summary,
    _test_ratio_by_domain,
)
from knowledge_portal.generators.audit.js_antipatterns import _scan_js_vue_antipatterns
from knowledge_portal.generators.audit.project_hygiene import _check_llms_txt_drift, _check_pyproject_and_lockfiles
from knowledge_portal.generators.audit.reliability import _scan_python_ast_v4

logger = get_logger(__name__)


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


_CORS_WILDCARD_RE = re.compile(
    r"""allow_origins\s*=\s*\[\s*["']\*["']\s*\]|Access-Control-Allow-Origin["']?\s*[:,]\s*["']\*["']""", re.IGNORECASE
)


_XSS_HTML_RE = re.compile(r"\b(?:v-html\s*=|dangerouslySetInnerHTML|\.innerHTML\s*=)")


_CONSOLE_LOG_RE = re.compile(r"\bconsole\.log\s*\(")


_PROBE_HEALTH_RE = re.compile(r"""["'](?:/api(?:/v\d+)?)?/healthz?["']""")


_PROBE_READY_RE = re.compile(r"""["'](?:/api(?:/v\d+)?)?/readyz?["']""")


_UNBOUNDED_SELECT_RE = re.compile(
    r"""["']\s*SELECT\s+(?!COUNT\s*\(|SUM\s*\(|MAX\s*\(|MIN\s*\(|AVG\s*\(|1\b)[^"'\n]{4,140}\bFROM\s+[a-zA-Z_][a-zA-Z0-9_]*[^"'\n]*["']""",
    re.IGNORECASE,
)


_CLI_PATH_HINTS = ("cli", "script", "scripts/", "tools/", "manage.py", "__main__.py", "bin/")


_SOURCE_EXTS = (".py", ".ts", ".tsx", ".js", ".jsx", ".vue", ".sql")
_FRONTEND_EXTS = (".ts", ".tsx", ".js", ".jsx", ".vue")

# (rule, severity, detail, regex, applies-to-frontend-only) for simple single-regex line rules
_LINE_RULES: list[tuple[str, str, str, re.Pattern[str], bool]] = [
    ("TLS_VERIFY_FALSE", "HIGH", "TLS certificate verification disabled (`verify=False`).", _VERIFY_FALSE_RE, False),
    ("CORS_WILDCARD", "MEDIUM", "Permissive CORS wildcard (`*`) configured.", _CORS_WILDCARD_RE, False),
    ("XSS_UNSAFE_HTML", "HIGH", "Unsafe HTML injection sink (`v-html` / `innerHTML`).", _XSS_HTML_RE, True),
]


def _load_schema_tables(data_dir: Path | None) -> list[str]:
    """DB schema table names (if available) to check unreferenced tables in the same walk."""
    if data_dir is None:
        return []
    schema_file = Path(data_dir) / "db-schema.json"
    if not schema_file.is_file():
        return []
    try:
        sc = json.loads(schema_file.read_text(encoding="utf-8"))
        return [str(t.get("name", "")) for t in (sc.get("tables") or []) if isinstance(t, dict) and t.get("name")]
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        logger.debug("unreadable %s: %s", schema_file, exc)
        return []


def _note_probes(acc: _Accumulators, rel: str, src: str) -> None:
    """Remember whether a health/readiness probe exists and in which files."""
    for rx, attr in ((_PROBE_HEALTH_RE, "has_health_probe"), (_PROBE_READY_RE, "has_ready_probe")):
        if rx.search(src):
            setattr(acc, attr, True)
            if rel not in acc.probe_files and len(acc.probe_files) < 10:
                acc.probe_files.append(rel)


def _scan_line(acc: _Accumulators, s: str, rel: str, lineno: int, ext: str, is_cli: bool) -> None:
    """Security / observability / unbounded-SELECT checks for one stripped source line."""
    for rule_name, rx, sev in _SECRET_REGEXES:
        if rx.search(s):
            acc.owasp_findings.append(
                {
                    "severity": sev,
                    "rule": rule_name,
                    "path": rel,
                    "line": lineno,
                    "detail": f"Potential {rule_name} literal detected.",
                }
            )
            break
    is_frontend = ext in _FRONTEND_EXTS
    for rule, sev, detail, rx, frontend_only in _LINE_RULES:
        if (is_frontend or not frontend_only) and rx.search(s):
            acc.owasp_findings.append({"severity": sev, "rule": rule, "path": rel, "line": lineno, "detail": detail})
    if is_frontend and not is_cli and _CONSOLE_LOG_RE.search(s):
        acc.counters["prod_console_log_count"] += 1
        if len(acc.obs_samples) < 20:
            acc.obs_samples.append({"kind": "console.log()", "path": rel, "line": lineno})
    if ext in (".py", ".ts", ".js"):
        m_sel = _UNBOUNDED_SELECT_RE.search(s)
        if m_sel:
            frag = m_sel.group(0).upper()
            if "LIMIT" not in frag and "WHERE" not in frag:
                acc.unbounded_selects.append({"path": rel, "line": lineno, "snippet": m_sel.group(0)[:85]})


def _scan_lines(acc: _Accumulators, src: str, rel: str, ext: str, is_cli: bool) -> None:
    """Run the per-line checks over every non-comment line of a source file."""
    for lineno, line in enumerate(src.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith(("#", "//", "*")) or "nosec" in s:
            continue
        _scan_line(acc, s, rel, lineno, ext, is_cli)


def _scan_ast_or_js(acc: _Accumulators, rel: str, src: str, ext: str, is_test: bool, is_cli: bool) -> None:
    """Single-pass Python AST checks, or JS/TS/Vue antipattern scan for production frontend code."""
    if ext == ".py":
        _scan_python_ast_v4(
            rel=rel,
            src=src,
            is_test=is_test,
            is_cli=is_cli,
            owasp_findings=acc.owasp_findings,
            silent_except=acc.silent_except,
            missing_timeout=acc.missing_timeout,
            async_blocking=acc.async_blocking,
            obs_samples=acc.obs_samples,
            n_plus_one=acc.n_plus_one,
            unprotected_routes=acc.unprotected_routes,
            missing_resp_model=acc.missing_resp_model,
            test_smells=acc.test_smells,
            counters=acc.counters,
            py_runtime_v2=acc.py_runtime_v2,
        )
    elif not is_test and ext in _FRONTEND_EXTS:
        acc.fe_runtime_bugs.extend(_scan_js_vue_antipatterns(rel, src, ext))


def _analyze_file(acc: _Accumulators, fpath: Path, rel: str, ext: str, size_bytes: int) -> None:
    """Run every health-v4 check on one file and accumulate the results."""
    is_test = _is_test_rel(rel)
    is_cli = any(h in rel.lower() for h in _CLI_PATH_HINTS)
    if ext != ".sql":
        if is_test:
            acc.test_file_rels.append(rel)
        else:
            acc.prod_by_domain[_domain_bucket(rel)] += 1

    try:
        src = fpath.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        logger.debug("skip unreadable %s: %s", fpath, exc)
        return

    loc = max(1, src.count("\n") + 1)
    size_kb = round(size_bytes / 1024.0, 1)
    if not is_test and ext != ".sql" and (loc > 800 or size_kb > 30.0):
        acc.context_bombs.append({"path": rel, "loc": loc, "size_kb": size_kb})

    # Track referenced DB tables in production code
    if acc.schema_tables and not is_test:
        for tname in acc.schema_tables:
            if tname not in acc.referenced_tables and tname in src:
                acc.referenced_tables.add(tname)

    if not is_test and ext in (".py", ".ts", ".js"):
        _note_probes(acc, rel, src)
    if not is_test:
        _scan_lines(acc, src, rel, ext, is_cli)
    _scan_ast_or_js(acc, rel, src, ext, is_test, is_cli)


def _candidate_files(project_dir: Path, max_files: int) -> Any:
    """Yield (path, rel, ext, size_bytes) for scannable files, honouring the max_files cap per directory."""
    scanned = 0
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORE_DIRS and not d.startswith("."))
        for fname in files:
            if scanned >= max_files:
                break
            ext = os.path.splitext(fname)[1].lower()
            if ext not in _SOURCE_EXTS or _is_generated_asset(fname):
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
            yield fpath, rel, ext, size_bytes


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

    # Phase 1: collect (single walk over the tree)
    acc = _Accumulators()
    acc.schema_tables = _load_schema_tables(data_dir)
    for fpath, rel, ext, size_bytes in _candidate_files(project_dir, max_files):
        _analyze_file(acc, fpath, rel, ext, size_bytes)

    # Phase 2: analyse (project-level checks)
    top_risks, coupling_enriched, bus_by_dom = _codescene_risk(complexity, git_crime_scene, coverage)
    openapi_info = _openapi_freshness(project_dir)
    by_domain = _test_ratio_by_domain(acc, coverage)
    sc_info = _check_pyproject_and_lockfiles(project_dir)
    acc.context_bombs.sort(key=lambda b: (-int(b["loc"]), -float(b["size_kb"])))
    llms_drift = _check_llms_txt_drift(project_dir, data_dir)

    sev_counts = Counter(f["severity"] for f in acc.owasp_findings)
    acc.owasp_findings.sort(key=lambda f: (_SEV_ORDER.get(f["severity"], 4), f["path"], f["line"]))
    frontend_section, runtime_section, fe_sev = _runtime_sections(acc)
    rule_groups = {
        rule: [f for f in acc.py_runtime_v2 if f["rule"] == rule]
        for rule in ("MUTABLE_DEFAULT_ARG", "UNCLOSED_RESOURCE", "SWALLOWED_EXCEPTION", "LATE_BINDING_CLOSURE")
    }
    unreferenced_tables = sorted(t for t in acc.schema_tables if t not in acc.referenced_tables)

    # Phase 3: serialise
    return {
        "codescene_risk": _codescene_section(git_crime_scene, top_risks, coupling_enriched, bus_by_dom),
        "owasp_audit": {
            "findings_count": len(acc.owasp_findings),
            "by_severity": {
                "CRITICAL": sev_counts["CRITICAL"],
                "HIGH": sev_counts["HIGH"],
                "MEDIUM": sev_counts["MEDIUM"],
            },
            "findings": acc.owasp_findings[:40],
        },
        "reliability_ast": _reliability_section(acc, rule_groups),
        "frontend_runtime_bugs": frontend_section,
        "runtime_bugs_v2": runtime_section,
        "observability": _observability_section(acc),
        "db_governance": _db_governance_section(acc, unreferenced_tables),
        "api_governance": _api_governance_section(acc, openapi_info),
        "test_quality": {
            "by_domain": by_domain[:20],
            "test_smells_count": len(acc.test_smells),
            "test_smells": acc.test_smells[:30],
        },
        "supply_chain_and_ai": {
            **sc_info,
            "context_bombs_count": len(acc.context_bombs),
            "context_bombs": acc.context_bombs[:20],
            "llms_txt_drift": llms_drift,
        },
        "semantic_clones": prefetch.take(f"clones:{project_dir}", lambda: analyze_semantic_clones(project_dir)),
        "severity_summary": _severity_summary(acc, sev_counts, fe_sev, rule_groups, unreferenced_tables),
    }
