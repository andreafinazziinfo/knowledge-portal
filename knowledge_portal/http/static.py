"""Static serving: the packaged UI, generated data files, llms.txt and the optional-wrapper stub."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from knowledge_portal.http.logs import log_error
from knowledge_portal.http.security import safe_resolve_under

if TYPE_CHECKING:
    from knowledge_portal.http.handler import PortalRequestHandler

LLMS_PATHS = ("/llms.txt", "/llms-full.txt")
_JS_STUB = b"/* optional offline wrapper omitted in HTTP mode */\n"


def static_root(h: PortalRequestHandler, path: str) -> tuple[Path, str, bool]:
    """Map a URL path to (root directory, path relative to it, is_generated).

    /data/* and /views/data/* are generated per project and come from the data directory;
    everything else is the read-only packaged UI.
    """
    if path.startswith("/data/"):
        return h._data_dir(), path[len("/data") :], True
    if path.startswith("/views/data/"):
        return h._portal_dir() / "views" / "data", path[len("/views/data") :], True
    if path.startswith("/views/"):
        # Generated views (e.g. `knowledge-portal floorplan`) overlay the packaged ones.
        overlay = h._portal_dir() / "views"
        candidate = safe_resolve_under(overlay, path[len("/views") :], url_encoded=True)
        if candidate is not None and candidate.is_file():
            return overlay, path[len("/views") :], False
    return h.template_dir, path, False


def serve_file(h: PortalRequestHandler, file_path: Path) -> None:
    """Send ``file_path`` with a guessed content type (500 on read errors)."""
    content_type = h.guess_type(str(file_path))
    try:
        data = file_path.read_bytes()
    except OSError as exc:
        log_error(getattr(h, "command", "-"), getattr(h, "path", "-"), exc)
        h.send_error(500, "Error reading file")
        return
    try:
        h.send_response(200)
        h.send_cors_headers()
        h.send_header("Content-Type", content_type)
        h.send_header("Content-Length", str(len(data)))
        h.end_headers()
        h.wfile.write(data)
    except (BrokenPipeError, ConnectionResetError):
        # The client went away mid-response (navigation, closed tab): nothing to report, and the
        # socket is gone, so trying to send a 500 would only raise again.
        h.close_connection = True


def serve_llms(h: PortalRequestHandler, path: str) -> None:
    """Serve a generated llms.txt / llms-full.txt, or a 404 JSON hint when it has not been generated."""
    fname = path.lstrip("/")
    candidate = h._portal_dir() / fname
    if not candidate.is_file():
        h.send_json({"ok": False, "error": f"{fname} has not been generated (run a scan or rebuild first)"}, status=404)
        return
    data = candidate.read_bytes()
    h.send_response(200)
    h.send_cors_headers()
    h.send_header("Content-Type", "text/plain; charset=utf-8")
    h.send_header("Content-Length", str(len(data)))
    h.end_headers()
    h.wfile.write(data)


def serve_static(h: PortalRequestHandler, path: str) -> None:
    """Serve a UI/data file for ``path`` (``/`` maps to the dashboard), with the generated-data 404 fallbacks."""
    if path in ("/", "/index.html"):
        path = "/dashboard.html"
    root, rel, generated = static_root(h, path)
    target = safe_resolve_under(root, rel, url_encoded=True)
    if target and target.exists() and target.is_file():
        h.serve_file(target)
        return
    if generated and target and target.suffix.lower() == ".js":
        h.send_response(200)
        h.send_cors_headers()
        h.send_header("Content-Type", "application/javascript; charset=utf-8")
        h.send_header("Content-Length", str(len(_JS_STUB)))
        h.end_headers()
        if h.command != "HEAD":
            h.wfile.write(_JS_STUB)
        return
    if generated:
        h.send_json(
            {
                "ok": False,
                "error": "No generated portal data at this URL. Run `knowledge-portal scan <project>` first.",
                "hint": "knowledge-portal scan",
            },
            status=404,
        )
        return
    h.send_error(404, "File not found")
