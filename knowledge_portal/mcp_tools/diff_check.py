"""`check_diff`: diff analysis combining the slop guard, test oracle and Change Risk Score."""

from __future__ import annotations

import subprocess
from typing import Any

from knowledge_portal.core.gitsafe import safe_git_paths, safe_git_ref
from knowledge_portal.mcp_tools.budget_core import _truncate_to_token_cap
from knowledge_portal.mcp_tools.diff_guard import ai_slop_and_cheat_guard
from knowledge_portal.mcp_tools.queries import query_test_oracle


def check_diff(
    engine: Any,
    files: list[str] | None = None,
    base: str = "HEAD",
    max_tokens: int = 1500,
    test_oracle_gen: Any = None,
) -> dict[str, Any]:
    """Pre-commit / pre-PR diff guard with AI slop/cheat guard, Change Risk Score, and exact tests."""
    budget = max(400, min(int(max_tokens or 1500), 6000))
    try:
        base = safe_git_ref(base, "HEAD")
        safe_git_paths(files or [])
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "code": "invalid_git_argument"}
    target_files = [str(f).replace("\\", "/").lstrip("./") for f in (files or []) if str(f).strip()]

    if not target_files:
        try:
            proc = subprocess.run(
                ["git", "diff", "--name-only", "--end-of-options", base],
                cwd=str(engine.project_dir),
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0:
                target_files = [ln.strip().replace("\\", "/") for ln in proc.stdout.splitlines() if ln.strip()]
        except Exception:
            target_files = []

    violations: list[dict[str, str]] = []
    blast_d1_total = 0
    for f in target_files[:20]:
        if "frozen/" in f.lower() or f.lower().startswith("frozen/"):
            violations.append(
                {"rule": "P4_FROZEN_GATE", "path": f, "detail": "Modification inside frozen/ is strictly forbidden."}
            )
            continue
        imp = engine.impact(f, max_depth=1)
        blast_d1_total += int((imp.get("counts") or {}).get("d1", 0))

    slop_alerts = ai_slop_and_cheat_guard(engine.project_dir, target_files, base, engine.data_dir)
    oracle_res = query_test_oracle(
        engine, files=target_files, max_tests=6, include_slow=False, test_oracle_gen=test_oracle_gen
    )

    # Check data-contracts.json for Pydantic<->TS drift on touched files
    contract_alerts: list[dict[str, Any]] = []
    dc_data = engine._load_json("data-contracts.json") or {}
    if isinstance(dc_data, dict) and target_files:
        norm_targets = {f.lower() for f in target_files}
        for dr in dc_data.get("schema_drift") or []:
            if not isinstance(dr, dict):
                continue
            pf = str(dr.get("pydantic_file", "")).lower()
            tf = str(dr.get("ts_file", "")).lower()
            if pf in norm_targets or tf in norm_targets:
                contract_alerts.append(
                    {
                        "rule": "SCHEMA_DRIFT",
                        "severity": "WARN",
                        "pydantic_model": dr.get("pydantic_model"),
                        "ts_type": dr.get("ts_type"),
                        "missing_in_ts": (dr.get("missing_in_ts") or [])[:4],
                    }
                )
                if len(contract_alerts) >= 6:
                    break

    # Change Risk Score: churn x complexity x blast_radius (normalized 0-100)
    churn_factor = min(3.0, 1.0 + len(target_files) * 0.25)
    loc_sum = 0
    for f in target_files[:15]:
        p = engine.project_dir / f
        if p.is_file():
            try:
                loc_sum += sum(1 for _ in p.open("r", encoding="utf-8", errors="ignore"))
            except OSError:
                pass
    complexity_factor = min(3.5, 1.0 + (loc_sum / 500.0))
    blast_factor = min(4.0, 1.0 + blast_d1_total * 0.3)
    risk_score = min(100, round(churn_factor * complexity_factor * blast_factor * 4.5)) if target_files else 0

    has_block = bool(violations) or any(a.get("severity") == "BLOCK" for a in slop_alerts)
    status = "BLOCK" if has_block else ("WARN" if (slop_alerts or contract_alerts or risk_score >= 45) else "PASS")

    payload: dict[str, Any] = {
        "status": status,
        "base": base,
        "files_checked": target_files[:20],
        "change_risk_score": risk_score,
        "blast_radius_d1": blast_d1_total,
        "violations": violations,
        "slop_and_cheat_alerts": slop_alerts,
        "contract_alerts": contract_alerts,
        "recommended_tests": oracle_res.get("tests") or [],
        "test_command": oracle_res.get("command", ""),
    }
    return _truncate_to_token_cap(payload, cap=budget)
