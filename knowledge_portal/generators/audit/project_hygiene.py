"""Project-level hygiene checks: pyproject pinning, lockfiles, llms.txt drift."""

from __future__ import annotations

import importlib
import re
import subprocess
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger

logger = get_logger(__name__)


def _load_tomllib() -> Any:
    """Return the stdlib ``tomllib`` module (Python 3.11+) or None on older interpreters."""
    try:
        return importlib.import_module("tomllib")
    except ImportError:  # pragma: no cover
        return None


tomllib: Any = _load_tomllib()


_LOCKFILE_NAMES = (
    "poetry.lock",
    "uv.lock",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "Pipfile.lock",
    "requirements.lock",
)


def _read_pyproject_deps(cand: Path) -> list[str]:
    """Raw dependency specifiers of a pyproject.toml (via tomllib, or a regex fallback on Python 3.10)."""
    raw_deps: list[str] = []
    if tomllib is not None:
        try:
            parsed = tomllib.loads(cand.read_text(encoding="utf-8", errors="ignore"))
            proj = parsed.get("project") or {}
            raw_deps.extend(d for d in proj.get("dependencies") or [] if isinstance(d, str))
            for grp_deps in (proj.get("optional-dependencies") or {}).values():
                if isinstance(grp_deps, list):
                    raw_deps.extend(d for d in grp_deps if isinstance(d, str))
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            logger.debug("skip unparsable %s: %s", cand, exc)
    else:
        text = cand.read_text(encoding="utf-8", errors="ignore")
        for m_blk in re.finditer(r"(?m)^\s*dependencies\s*=\s*\[(.*?)\]", text, re.DOTALL):
            raw_deps.extend(m_dep.group(1) for m_dep in re.finditer(r"""["']([^"']+)["']""", m_blk.group(1)))
    return raw_deps


def _find_lockfiles(project_dir: Path) -> list[str]:
    """Relative paths of known lockfiles in the project root, ``backend/`` and ``frontend/``."""
    lockfiles: list[str] = []
    for base in (project_dir, project_dir / "backend", project_dir / "frontend"):
        if not base.is_dir():
            continue
        for lf in _LOCKFILE_NAMES:
            p = base / lf
            if p.is_file():
                lockfiles.append(str(p.relative_to(project_dir)).replace("\\", "/"))
    return lockfiles


def _check_pyproject_and_lockfiles(project_dir: Path) -> dict[str, Any]:
    """Check pyproject.toml dependency pinning (via tomllib or regex fallback) and lockfile presence."""
    unpinned: list[dict[str, str]] = []
    for cand in (project_dir / "pyproject.toml", project_dir / "backend" / "pyproject.toml"):
        if not cand.is_file():
            continue
        rel_f = str(cand.relative_to(project_dir)).replace("\\", "/")
        for dep in _read_pyproject_deps(cand):
            clean = dep.strip()
            if clean and "==" not in clean and "@ " not in clean:
                unpinned.append({"file": rel_f, "dep": clean[:70]})

    lockfiles = _find_lockfiles(project_dir)
    return {
        "pyproject_unpinned_count": len(unpinned),
        "pyproject_unpinned": unpinned[:25],
        "lockfiles_present": sorted(set(lockfiles)),
        "has_lockfile": len(lockfiles) > 0,
    }


def _check_llms_txt_drift(project_dir: Path, data_dir: Path | None) -> dict[str, Any]:
    """Compare llms.txt mtime vs latest git commit timestamp."""
    candidates: list[Path] = [project_dir / "llms.txt"]
    if data_dir is not None:
        candidates.append(Path(data_dir).parent / "llms.txt")
        candidates.append(Path(data_dir) / "llms.txt")
    found: Path | None = next((p for p in candidates if p.is_file()), None)
    if found is None:
        return {"status": "missing", "path": None, "drift_hours": None}

    rel_p = (
        str(found.relative_to(project_dir)).replace("\\", "/")
        if str(found).startswith(str(project_dir))
        else found.name
    )
    llms_mtime = found.stat().st_mtime
    latest_commit_ts: float | None = None
    if (project_dir / ".git").exists():
        try:
            proc = subprocess.run(  # nosec B603 B607  # noqa: S603  # fixed git argv, no shell, read-only
                ["git", "-C", str(project_dir), "log", "-1", "--format=%ct"],  # noqa: S607
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip().isdigit():
                latest_commit_ts = float(proc.stdout.strip())
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            logger.debug("git log unavailable: %s", exc)
            latest_commit_ts = None

    if latest_commit_ts is None:
        return {"status": "fresh", "path": rel_p, "drift_hours": 0.0}
    drift_h = round(max(0.0, (latest_commit_ts - llms_mtime) / 3600.0), 1)
    status = "stale" if drift_h >= 24.0 else "fresh"
    return {"status": status, "path": rel_p, "drift_hours": drift_h}
