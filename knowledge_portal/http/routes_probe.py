"""Health probes (/healthz, /readyz): exempt from read-auth and rate limiting."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any


if TYPE_CHECKING:
    from knowledge_portal.http.handler import PortalRequestHandler

_READY_CACHE: dict[str, tuple[tuple[int, int], bool]] = {}


def _probe_healthz(h: PortalRequestHandler) -> None:
    """Liveness: the process answers."""
    from knowledge_portal import __version__

    h.send_json({"status": "ok", "version": __version__})


def _readiness_reasons(h: PortalRequestHandler) -> list[str]:
    """Reasons the portal is not ready (empty list means ready)."""
    reasons: list[str] = []
    data_dir = h._data_dir()
    if not data_dir.is_dir():
        return ["data_dir_missing"]
    graph = data_dir / "graph.json"
    try:
        st = graph.stat()
    except OSError:
        reasons.append("no_data")  # nothing has been generated yet (run a scan or rebuild)
    else:
        sig = (st.st_mtime_ns, st.st_size)
        cached = _READY_CACHE.get(str(graph))
        if cached is None or cached[0] != sig:
            try:
                loadable = isinstance(json.loads(graph.read_text(encoding="utf-8")), dict)
            except (OSError, ValueError):
                loadable = False
            _READY_CACHE[str(graph)] = (sig, loadable)
            cached = _READY_CACHE[str(graph)]
        if not cached[1]:
            reasons.append("data_unreadable")
    if h._rebuild_state.get("phase") == "error":
        reasons.append("rebuild_failed")
    return reasons


def _probe_readyz(h: PortalRequestHandler) -> None:
    """Readiness: generated data present and loadable, no failed rebuild."""
    from knowledge_portal import __version__

    reasons = _readiness_reasons(h)
    body: dict[str, Any] = {"status": "ready" if not reasons else "not_ready", "version": __version__}
    body["rebuilding"] = bool(h._rebuild_state.get("rebuilding"))
    if reasons:
        body["reasons"] = reasons
    h.send_json(body, status=503 if reasons else 200)


_PROBE_ROUTES: dict[str, Callable[[PortalRequestHandler], None]] = {
    "/healthz": _probe_healthz,
    "/readyz": _probe_readyz,
}
