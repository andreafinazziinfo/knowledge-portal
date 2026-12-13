"""Historical trend log and actionable fix queue."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger

logger = get_logger(__name__)


def record_health_history(data_dir: Path, summary: dict[str, Any]) -> list[dict[str, Any]]:
    """Append snapshot to data/arch-health-history.json (keeps last 60 runs)."""
    hist_path = Path(data_dir) / "arch-health-history.json"
    history: list[dict[str, Any]] = []
    if hist_path.exists():
        try:
            loaded = json.loads(hist_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                history = loaded
        except (OSError, ValueError) as exc:
            logger.debug("ignore unreadable %s: %s", hist_path, exc)
            history = []

    snap = {
        "timestamp": round(time.time()),
        "health_score": summary.get("health_score", 0),
        "grade": summary.get("grade", "-"),
        "cycle_count": summary.get("cycle_count", 0),
        "orphan_count": summary.get("orphan_count", 0),
        "total_edges": summary.get("total_edges", 0),
    }
    history.append(snap)
    history = history[-60:]
    try:
        hist_path.parent.mkdir(parents=True, exist_ok=True)
        hist_path.write_text(json.dumps(history, indent=2), encoding="utf-8")
    except OSError as exc:
        logger.debug("cannot write %s: %s", hist_path, exc)
    return history


def _fix_item(priority: str, category: str, target: str, action: str) -> dict[str, Any]:
    """Build one fix-queue entry."""
    return {"priority": priority, "category": category, "target": target, "action": action}


def _p0_fixes(report: dict[str, Any], hv4: dict[str, Any]) -> list[dict[str, Any]]:
    """P0 actions: cycles, layer violations, critical OWASP findings, async blocking I/O."""
    queue: list[dict[str, Any]] = []
    for idx, cyc in enumerate((report.get("cycles") or [])[:3], 1):
        queue.append(
            _fix_item(
                "P0",
                "Cycle",
                " → ".join(cyc[:4]),
                f"Break circular dependency #{idx} ({len(cyc)} modules) via dependency inversion / shared interface.",
            )
        )

    queue.extend(
        _fix_item(
            "P0",
            "Layer",
            v.get("detail", ""),
            "Remove direct UI → DB import; route through API/service layer.",
        )
        for v in (report.get("layer_violations") or [])[:2]
    )

    owasp = hv4.get("owasp_audit") or {}
    queue.extend(
        _fix_item(
            "P0",
            "OWASP",
            f"{finding.get('path', '')}:{finding.get('line', 1)}",
            f"[{finding.get('rule', 'SEC')}] {finding.get('detail', 'Remediate security vulnerability.')}",
        )
        for finding in (owasp.get("findings") or [])[:3]
        if finding.get("severity") in ("CRITICAL", "HIGH")
    )

    rel_ast = hv4.get("reliability_ast") or {}
    queue.extend(
        _fix_item(
            "P0",
            "Reliability",
            f"{ab.get('path', '')}:{ab.get('line', 1)}",
            f"Replace blocking `{ab.get('call', 'io')}` inside async function `{ab.get('func', '')}` with async equivalent.",
        )
        for ab in (rel_ast.get("async_blocking") or [])[:2]
    )
    return queue


def _p1_fixes(report: dict[str, Any], hv4: dict[str, Any]) -> list[dict[str, Any]]:
    """P1 actions: risky hotspots, unprotected routes, N+1 queries, complex files."""
    queue: list[dict[str, Any]] = []
    cs_risk = hv4.get("codescene_risk") or {}
    queue.extend(
        _fix_item(
            "P1",
            "CodeScene Risk",
            r["path"],
            f"De-risk high-churn complex file (Risk={r['risk_score']}, McCabe={r['mccabe']}, Commits={r['commits']}, Cov={r['coverage_pct']}%).",
        )
        for r in (cs_risk.get("top_risks") or [])[:3]
        if float(r.get("risk_score", 0)) >= 10.0
    )

    api_gov = hv4.get("api_governance") or {}
    queue.extend(
        _fix_item(
            "P1",
            "API Auth",
            f"{rt.get('path', '')}:{rt.get('line', 1)}",
            f"Add authentication dependency (`Depends`) to mutating route `{rt.get('method', 'POST')} {rt.get('route', '')}`.",
        )
        for rt in (api_gov.get("unprotected_mutating_routes") or [])[:2]
    )

    db_gov = hv4.get("db_governance") or {}
    queue.extend(
        _fix_item(
            "P1",
            "DB N+1",
            f"{n1.get('path', '')}:{n1.get('line', 1)}",
            f"Batch query `{n1.get('call', 'execute')}` executed inside loop to eliminate N+1 DB round-trips.",
        )
        for n1 in (db_gov.get("n_plus_one_loops") or [])[:2]
    )

    comp = report.get("complexity") or {}
    queue.extend(
        _fix_item(
            "P1",
            "Complexity",
            f["path"],
            f"Refactor high-complexity file (McCabe={f['mccabe']}, MI={f['maintainability_index']}/100, LOC={f['loc']}).",
        )
        for f in (comp.get("top_complex_files") or [])[:2]
        if f.get("mccabe", 0) >= 25
    )

    git_info = report.get("git_crime_scene") or {}
    queue.extend(
        _fix_item(
            "P1",
            "Hotspot",
            h["path"],
            f"Stabilize frequent-churn hotspot ({h['commits']} commits / {h['lines_churned']} LOC churned in 90d).",
        )
        for h in (git_info.get("hotspots") or [])[:2]
        if h.get("commits", 0) >= 5
    )
    return queue


def _p2_fixes(report: dict[str, Any], hv4: dict[str, Any]) -> list[dict[str, Any]]:
    """P2 actions: ``SELECT *`` queries and oversized context-bomb files."""
    queue: list[dict[str, Any]] = []
    comp = report.get("complexity") or {}
    perf = comp.get("perf_bloat") or {}
    queue.extend(
        _fix_item(
            "P2",
            "SQL Perf",
            s["path"],
            f"Replace {s['select_star_count']}x `SELECT *` queries with explicit column projections.",
        )
        for s in (perf.get("sql_smells") or [])[:2]
    )

    sc_ai = hv4.get("supply_chain_and_ai") or {}
    queue.extend(
        _fix_item(
            "P2",
            "AI Context",
            bomb["path"],
            f"Split oversized file ({bomb['loc']} LOC / {bomb['size_kb']} KB) for better modularity & LLM context fit.",
        )
        for bomb in (sc_ai.get("context_bombs") or [])[:2]
    )
    return queue


def build_actionable_fix_queue(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Build Top 12 prioritized engineering actions ordered by ROI (Health Engine 4.0)."""
    hv4 = report.get("health_v4") or {}
    queue = _p0_fixes(report, hv4) + _p1_fixes(report, hv4) + _p2_fixes(report, hv4)
    return queue[:12]
