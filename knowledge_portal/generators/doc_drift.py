"""
Knowledge Portal — Living Doc-Drift Detector & PR Context Generator (ADR-077).
100% Python stdlib zero-dependency analyzer:
- Reads `git diff --name-only <base>..HEAD` (or explicit changed_files list)
- Detects `.md` docs / ADRs / `llms.txt` referencing changed modules that were NOT updated in the same diff
- Computes impacted tests and renders a concise Markdown PR comment (`knowledge-portal pr-comment`)

Strictly enforces P4 Gate (excludes frozen/).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from knowledge_portal.core.gitsafe import safe_git_ref
from knowledge_portal.core.log import get_logger

logger = get_logger(__name__)

_IGNORE_DIRS = frozenset({".git", "node_modules", "dist", "build", ".venv", "venv", "__pycache__", "frozen"})


def _git_diff_names(project_dir: Path, ref_arg: str) -> list[str] | None:
    """Return changed file names for one ``git diff`` ref range (None when git fails or prints nothing)."""
    try:
        proc = subprocess.run(  # nosec B603 B607  # noqa: S603  # fixed git argv, no shell, read-only
            ["git", "-C", str(project_dir), "diff", "--name-only", "--end-of-options", ref_arg],  # noqa: S607
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("git diff unavailable for %s: %s", ref_arg, exc)
        return None
    if proc.returncode == 0 and proc.stdout.strip():
        return [
            ln.strip().replace("\\", "/")
            for ln in proc.stdout.splitlines()
            if ln.strip() and "frozen/" not in ln.lower()
        ]
    return None


def _git_changed_files(project_dir: Path, base: str = "main") -> list[str]:
    """List files changed relative to ``base`` (falls back to the last commit)."""
    base = safe_git_ref(base, "main")
    if not (project_dir / ".git").exists():
        return []
    for ref_arg in (f"{base}...HEAD", f"{base}..HEAD", "HEAD~1..HEAD"):
        names = _git_diff_names(project_dir, ref_arg)
        if names is not None:
            return names
    return []


_GENERIC_STEMS = ("index", "utils", "types", "models", "config", "common", "helpers", "__init__")


def _build_token_map(code_changed: list[str]) -> dict[str, str]:
    """Lookup tokens (relative path and meaningful stems >= 5 chars) mapped to the changed file they stand for."""
    token_to_code: dict[str, str] = {}
    for cf in code_changed:
        token_to_code[cf] = cf
        stem = Path(cf).stem
        if len(stem) >= 5 and stem.lower() not in _GENERIC_STEMS:
            token_to_code[stem] = cf
    return token_to_code


def _find_stale_docs(project_dir: Path, changed_set: set[str], token_to_code: dict[str, str]) -> list[dict[str, Any]]:
    """Markdown docs / llms.txt that mention changed code but were not themselves changed."""
    stale_docs: list[dict[str, Any]] = []
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORE_DIRS and not d.startswith("."))
        for fname in files:
            if not fname.endswith(".md") and fname != "llms.txt":
                continue
            fpath = Path(root) / fname
            rel = str(fpath.relative_to(project_dir)).replace("\\", "/")
            if rel in changed_set or "frozen/" in rel.lower():
                continue
            try:
                if fpath.stat().st_size > 250_000:
                    continue
                txt = fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            hits = sorted({src_f for tok, src_f in token_to_code.items() if tok in txt})
            if hits:
                stale_docs.append({"doc": rel, "referenced_changed_files": hits[:6]})
    return stale_docs


def _find_impacted_tests(project_dir: Path, code_changed: list[str]) -> list[str]:
    """Candidate impacted tests by stem match against the changed code files."""
    impacted_tests: list[str] = []
    stems = {Path(c).stem.lower() for c in code_changed if len(Path(c).stem) >= 4}
    if stems:
        for root, dirs, files in os.walk(project_dir):
            dirs[:] = sorted(d for d in dirs if d not in _IGNORE_DIRS and not d.startswith("."))
            for fname in files:
                low = fname.lower()
                is_test_name = low.startswith("test_") or ".spec." in low or ".test." in low
                if is_test_name and any(st in low for st in stems):
                    rel = str((Path(root) / fname).relative_to(project_dir)).replace("\\", "/")
                    impacted_tests.append(rel)
    return impacted_tests


def detect_doc_drift(
    project_dir: Path,
    base: str = "main",
    changed_files: list[str] | None = None,
) -> dict[str, Any]:
    """Identify documentation files that reference changed code modules without being updated."""
    project_dir = Path(project_dir).resolve()
    base = safe_git_ref(base, "main")
    changed = list(changed_files) if changed_files is not None else _git_changed_files(project_dir, base=base)
    changed_set = {c.replace("\\", "/") for c in changed if "frozen/" not in c.lower()}
    code_changed = [c for c in changed_set if not c.lower().endswith((".md", ".txt", ".json", ".lock"))]

    token_to_code = _build_token_map(code_changed)
    stale_docs = _find_stale_docs(project_dir, changed_set, token_to_code) if token_to_code else []
    impacted_tests = _find_impacted_tests(project_dir, code_changed)

    stale_docs.sort(key=lambda d: (-len(d["referenced_changed_files"]), d["doc"]))
    return {
        "base_ref": base,
        "changed_files_count": len(changed_set),
        "code_files_changed": sorted(code_changed)[:40],
        "stale_docs_count": len(stale_docs),
        "stale_docs": stale_docs[:25],
        "impacted_tests": sorted(set(impacted_tests))[:25],
    }


def render_pr_comment_markdown(drift: dict[str, Any], health_report: dict[str, Any] | None = None) -> str:
    """Render a ready-to-post GitHub/GitLab PR review comment."""
    lines = [
        "## 🧭 Knowledge Portal — PR Intelligence & Doc-Drift Report",
        "",
        f"- **Base Ref**: `{drift.get('base_ref', 'main')}` · **Changed Files**: `{drift.get('changed_files_count', 0)}`",
    ]
    if health_report and isinstance(health_report.get("summary"), dict):
        s = health_report["summary"]
        hv4 = health_report.get("health_v4") or {}
        ow = (hv4.get("owasp_audit") or {}).get("findings_count", 0)
        lines.append(
            f"- **Architecture Health**: **{s.get('health_score', 0)}/100 (Grade {s.get('grade', '-')})** · "
            f"Cycles: `{s.get('cycle_count', 0)}` · OWASP Findings: `{ow}`"
        )
    stale = drift.get("stale_docs") or []
    lines.extend(["", f"### 📝 Candidate Stale Documentation ({len(stale)})", ""])
    if stale:
        for d in stale[:10]:
            refs = ", ".join(f"`{r}`" for r in d["referenced_changed_files"])
            lines.append(f"- `{d['doc']}` references modified code: {refs}")
    else:
        lines.append("- ✅ No stale Markdown docs or ADRs detected for this diff.")

    tests = drift.get("impacted_tests") or []
    if tests:
        lines.extend(
            ["", f"### 🧪 Suggested Impacted Tests ({len(tests)})", "", f"```bash\npytest {' '.join(tests[:8])}\n```"]
        )
    lines.append("")
    return "\n".join(lines)
