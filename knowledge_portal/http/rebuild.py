"""Background portal rebuild: shared progress state, the single-flight lock and the worker."""

from __future__ import annotations

import threading
from pathlib import Path

from knowledge_portal.http.engine_cache import invalidate_engine_cache
from knowledge_portal.http.logs import log_error

_REBUILD_LOCK = threading.Lock()
_REBUILD_STATE: dict[str, object] = {
    "rebuilding": False,
    "phase": "idle",
    "processed": 0,
    "total": 4,
    "percent": 0,
    "message": "Idle",
}


def run_background_rebuild(
    state: dict[str, object],
    lock: threading.Lock,
    project_dir: Path,
    data_dir: Path,
    portal_dir: Path,
    method: str = "POST",
    path: str = "-",
) -> None:
    """Run a full parallel rebuild, publishing progress in ``_REBUILD_STATE``; always releases the lock."""
    try:
        from knowledge_portal.orchestrator import run_portal_rebuild

        state.update(
            {
                "rebuilding": True,
                "phase": "scan",
                "processed": 1,
                "percent": 25,
                "message": "Running 3-Wave parallel portal rebuild...",
            }
        )
        summary = run_portal_rebuild(
            project_dir, data_dir, portal_dir=portal_dir, use_cache=True, parallel=True, emit_js=False
        )
        state.update(
            {
                "rebuilding": False,
                "phase": "done",
                "processed": 4,
                "percent": 100,
                "message": f"Rebuild complete ({summary.get('elapsed_sec', 0)}s)",
            }
        )
    except Exception as exc:  # noqa: BLE001 - thread boundary: any failure must end up in the status, not kill the worker
        log_error(method, path, exc)
        state.update({"rebuilding": False, "phase": "error", "message": "Rebuild failed (see server log)"})
    finally:
        invalidate_engine_cache()
        if lock.locked():
            lock.release()
