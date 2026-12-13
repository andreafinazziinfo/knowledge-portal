"""Small, safe wrapper around the ``git`` CLI used by the MCP tools (no shell, bounded, never raises)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from knowledge_portal.core.log import get_logger

logger = get_logger(__name__)


def run_git(project_dir: Path, args: list[str], timeout: float) -> subprocess.CompletedProcess[str] | None:
    """Run ``git <args>`` in ``project_dir``; return None when git is unavailable, fails to start or times out.

    Callers pass arguments that were validated with ``safe_git_ref`` / ``safe_git_paths``; no shell is involved.
    """
    git = shutil.which("git")
    if git is None:
        logger.debug("git executable not found")
        return None
    try:
        return subprocess.run(  # noqa: S603  (fixed executable, validated arguments, no shell)
            [git, *args],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        logger.warning("git %s failed to run", " ".join(args[:2]), exc_info=True)
        return None
