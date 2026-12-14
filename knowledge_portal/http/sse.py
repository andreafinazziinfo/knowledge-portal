"""Server-sent events: the live-event stream, its connection cap and the shutdown flag."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from knowledge_portal.core.log import get_logger

if TYPE_CHECKING:
    from knowledge_portal.http.handler import PortalRequestHandler

MAX_SSE_CLIENTS = 16
_SSE_SLOTS = threading.BoundedSemaphore(MAX_SSE_CLIENTS)
_SHUTDOWN = threading.Event()  # set on SIGTERM/SIGINT; SSE loops end so the server can exit
_log = get_logger(__name__)


def _api_live_events(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/live-events: keep-alive SSE stream (capped at MAX_SSE_CLIENTS connections)."""
    if not _SSE_SLOTS.acquire(blocking=False):
        h.send_json({"ok": False, "error": "Too many live-event connections"}, status=503)
        return
    try:
        h.send_response(200)
        h.send_cors_headers()
        h.send_header("Content-Type", "text/event-stream")
        h.send_header("Cache-Control", "no-cache")
        h.send_header("Connection", "keep-alive")
        h.end_headers()
        try:
            h.wfile.write(b'data: {"status": "connected"}\n\n')
            h.wfile.flush()
            for _ in range(30):
                if _SHUTDOWN.wait(2.0):
                    break
                h.wfile.write(b": ping\n\n")
                h.wfile.flush()
        except (OSError, ValueError):
            _log.debug("live-events client went away")
    finally:
        _SSE_SLOTS.release()
