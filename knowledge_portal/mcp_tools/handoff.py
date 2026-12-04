"""`build_handoff_pack`: portable cross-agent snapshot."""

from __future__ import annotations

import subprocess
import time
from typing import Any

from knowledge_portal.mcp_tools.budget_core import _truncate_to_token_cap, estimate_tokens
from knowledge_portal.mcp_tools.diff_check import check_diff


def build_handoff_pack(
    engine: Any,
    task: str = "",
    files: list[str] | None = None,
    max_tokens: int = 1500,
    test_oracle_gen: Any = None,
) -> dict[str, Any]:
    """Generate a portable, verifiable cross-agent handoff snapshot (<= 1500 tok)."""
    budget = max(400, min(int(max_tokens or 1500), 4000))
    diff_res = check_diff(engine, files=files, base="HEAD", max_tokens=budget // 2, test_oracle_gen=test_oracle_gen)
    if isinstance(diff_res, dict) and diff_res.get("code") == "invalid_git_argument":
        return diff_res
    health = engine.health_audit()
    h_sum = (health.get("summary") or {}) if isinstance(health, dict) else {}

    branch = ""
    head_sha = ""
    try:
        b = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(engine.project_dir),
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        h = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(engine.project_dir),
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        branch = b.stdout.strip() if b.returncode == 0 else ""
        head_sha = h.stdout.strip() if h.returncode == 0 else ""
    except Exception:
        pass

    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "task": task or "Current workspace handoff",
        "git": {"branch": branch, "head": head_sha},
        "files_touched": diff_res.get("files_checked") or [],
        "diff_status": diff_res.get("status", "PASS"),
        "change_risk_score": diff_res.get("change_risk_score", 0),
        "health_snapshot": {
            "score": h_sum.get("health_score"),
            "grade": h_sum.get("grade"),
            "cycles": h_sum.get("cycle_count", 0),
        },
        "active_invariants": ["P4_FROZEN_GATE", "NO_UI_TO_DB", "ZERO_CIRCULAR_DEPS", "AUTH_ON_MUTATING_API"],
        "verification_command": diff_res.get("test_command") or "pytest -q",
        "slop_alerts": (diff_res.get("slop_and_cheat_alerts") or [])[:5],
        "next_steps": [
            "Review files_touched and active_invariants before editing.",
            f"Run `{diff_res.get('test_command') or 'pytest -q'}` after changes.",
        ],
    }
    payload = _truncate_to_token_cap(payload, cap=budget)
    payload["estimated_tokens"] = estimate_tokens(payload)
    return payload
