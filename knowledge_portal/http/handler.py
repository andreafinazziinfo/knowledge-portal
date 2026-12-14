"""The request handler: Host/auth/rate-limit guards, JSON helpers and GET/POST/OPTIONS dispatch."""

from __future__ import annotations

import contextlib
import json
import mimetypes
import os
import urllib.parse
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.core.paths import portal_dir_for, resolve_ui_dir
from knowledge_portal.core.ratelimit import retry_after_header
from knowledge_portal.http import ratelimit as _rl
from knowledge_portal.http import static as _static
from knowledge_portal.http.logs import log_access, log_error
from knowledge_portal.http.params import BadRequest
from knowledge_portal.http.rebuild import _REBUILD_LOCK, _REBUILD_STATE, run_background_rebuild
from knowledge_portal.http.routes_api import _GET_ROUTES
from knowledge_portal.http.routes_post import _POST_ROUTES
from knowledge_portal.http.routes_probe import _PROBE_ROUTES
from knowledge_portal.http.security import (
    _is_public_read,
    _require_auth_mode,
    _split_host,
    allowed_hosts,
    cors_headers,
    mutation_authorization,
    security_headers,
    token_matches,
)

mimetypes.add_type("application/wasm", ".wasm")

MAX_POST_BYTES = 64 * 1024
_log = get_logger(__name__)


def get_template_dir() -> Path:
    """Packaged UI directory (read-only). Kept for backward compatibility; see core.paths.resolve_ui_dir."""
    return resolve_ui_dir()


class PortalRequestHandler(SimpleHTTPRequestHandler):
    """Serves the portal UI, generated data and the REST/SSE API for one project."""

    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".wasm": "application/wasm"}  # noqa: RUF012
    template_dir = get_template_dir()  # UI directory (read-only static files)
    data_dir: Path | None = None  # generated data; None -> legacy "<template_dir>/data" (embedders/tests)
    project_dir = Path.cwd()
    _rebuild_lock = _REBUILD_LOCK
    _rebuild_state = _REBUILD_STATE

    # ---- paths -----------------------------------------------------------------------------------------
    def _data_dir(self) -> Path:
        """Directory of generated data files."""
        return self.data_dir if self.data_dir is not None else self.template_dir / "data"

    def _portal_dir(self) -> Path:
        """The ``.portal`` directory that holds the data directory."""
        return portal_dir_for(self._data_dir())

    # ---- logging ---------------------------------------------------------------------------------------
    def log_message(self, format: str, *args: Any) -> None:
        """Access log (JSON line, disabled with PORTAL_ACCESS_LOG=0)."""
        client = self.client_address[0] if self.client_address else "-"
        log_access(
            str(client),
            str(getattr(self, "command", "-")),
            str(getattr(self, "path", "-")),
            format % args if args else format,
        )

    def _log_error(self, exc: BaseException) -> None:
        """Log an unexpected error for the current request."""
        log_error(str(getattr(self, "command", "-")), str(getattr(self, "path", "-")), exc)

    def _internal_error(self, exc: BaseException) -> None:
        """Log ``exc`` and answer 500 without leaking details."""
        self._log_error(exc)
        with contextlib.suppress(OSError):  # client already gone; nothing more to send
            self.send_json({"ok": False, "error": "Internal server error"}, status=500)

    # ---- headers ---------------------------------------------------------------------------------------
    def send_security_headers(self) -> None:
        """Send the hardening headers and the Content-Security-Policy."""
        for name, value in security_headers():
            self.send_header(name, value)

    def send_cors_headers(self) -> None:
        """No CORS headers by default; echo Origin only when listed in PORTAL_CORS_ORIGINS."""
        origin = self.headers.get("Origin", "") if self.headers else ""
        for name, value in cors_headers(origin):
            self.send_header(name, value)
        self.send_security_headers()

    # ---- guards ----------------------------------------------------------------------------------------
    def _allowed_hosts(self) -> set[str] | None:
        """Return the Host allowlist, or None when the check is disabled ('*')."""
        addr = getattr(self.server, "server_address", None)
        bound = str(addr[0]) if isinstance(addr, tuple) and addr else ""
        return allowed_hosts(bound)

    def _host_ok(self) -> bool:
        """True when the Host header is absent or allowed."""
        header = self.headers.get("Host", "")
        if not header:
            return True
        allowed = self._allowed_hosts()
        return allowed is None or _split_host(header) in allowed

    def _reject_bad_host(self) -> bool:
        """Send 403 and return True when the Host header is not allowed (DNS rebinding guard)."""
        if self._host_ok():
            return False
        self.send_json({"ok": False, "error": "Forbidden: unrecognised Host header"}, status=403)
        return True

    def is_mutation_authorized(self) -> tuple[bool, int, str]:
        """(allowed, status, message) for a mutating request, honouring read-only mode and the API token."""
        return mutation_authorization(self.headers)

    def _token_matches(self, expected: str) -> bool:
        """Constant-time comparison of the request token with ``expected``."""
        return token_matches(self.headers, expected)

    def _send_json_error(self, status: int, payload: dict[str, object], extra: tuple[tuple[str, str], ...]) -> None:
        """Send a JSON error with extra headers (used for 401/429); honours HEAD."""
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_cors_headers()
        for name, value in extra:
            self.send_header(name, value)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if getattr(self, "command", "") != "HEAD":
            self.wfile.write(body)

    def _reject_unauthenticated_read(self, path: str) -> bool:
        """PORTAL_REQUIRE_AUTH=all: send 401 and return True when a read lacks a valid token."""
        if _require_auth_mode() != "all" or _is_public_read(path):
            return False
        expected = os.environ.get("PORTAL_API_TOKEN", "")
        if expected and self._token_matches(expected):
            return False
        self._send_json_error(
            401, {"ok": False, "error": "Unauthorized"}, (("WWW-Authenticate", 'Bearer realm="knowledge-portal"'),)
        )
        return True

    def _reject_rate_limited(self, path: str) -> bool:
        """Send 429 + Retry-After and return True when the client exceeded the limit for `path`."""
        if path not in _rl._RATE_LIMITED_PATHS:
            return False
        limiter = _rl._get_limiter()
        if limiter is None:
            return False
        client = str(self.client_address[0]) if self.client_address else "-"
        allowed, retry = limiter.acquire(client)
        if allowed:
            return False
        self._send_json_error(
            429,
            {"ok": False, "error": "Too many requests", "retry_after": retry_after_header(retry)},
            (("Retry-After", retry_after_header(retry)),),
        )
        return True

    # ---- responses -------------------------------------------------------------------------------------
    def send_json(self, data: object, status: int = 200) -> None:
        """Send ``data`` as pretty-printed JSON with the given status."""
        content = json.dumps(data, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if getattr(self, "command", "") != "HEAD":
            self.wfile.write(content)

    def _read_json_body(self) -> dict[str, Any] | None:
        """Read and validate a JSON object body; sends the error response and returns None on failure."""
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            self.send_json({"ok": False, "error": "Invalid Content-Length"}, status=400)
            return None
        if length < 0:
            self.send_json({"ok": False, "error": "Invalid Content-Length"}, status=400)
            return None
        if length > MAX_POST_BYTES:
            self.send_json({"ok": False, "error": f"Request body too large (max {MAX_POST_BYTES} bytes)"}, status=413)
            return None
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if length > 0 else ""
        if not raw.strip():
            return {}
        try:
            payload = json.loads(raw)
        except ValueError:
            self.send_json({"ok": False, "error": "Invalid JSON body"}, status=400)
            return None
        if not isinstance(payload, dict):
            self.send_json({"ok": False, "error": "JSON body must be an object"}, status=400)
            return None
        return payload

    def _run_background_rebuild(self) -> None:
        """Rebuild the portal data in the current thread (invoked on a worker thread by POST /api/rebuild)."""
        run_background_rebuild(
            PortalRequestHandler._rebuild_state,
            PortalRequestHandler._rebuild_lock,
            self.project_dir,
            self._data_dir(),
            self._portal_dir(),
            str(getattr(self, "command", "-")),
            str(getattr(self, "path", "-")),
        )

    # ---- verbs -----------------------------------------------------------------------------------------
    def do_HEAD(self) -> None:
        """HEAD is GET without a body."""
        self.do_GET()

    def do_OPTIONS(self) -> None:
        """CORS preflight (still subject to the Host allowlist)."""
        if self._reject_bad_host():
            return
        self.send_response(200)
        self.send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:
        """POST: Host, auth, rate-limit and Content-Type checks, then the POST route table."""
        if self._reject_bad_host():
            return
        ok, code, msg = self.is_mutation_authorized()
        if not ok:
            self.send_json({"ok": False, "error": msg}, status=code)
            return
        if self._reject_rate_limited(urllib.parse.urlparse(self.path).path):
            return
        ctype = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self.send_json({"ok": False, "error": "Content-Type must be application/json"}, status=415)
            return
        try:
            self._handle_post()
        except BadRequest as exc:
            self.send_json({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:  # noqa: BLE001 - last-resort boundary: log, answer 500 without details
            self._internal_error(exc)

    def _handle_post(self) -> None:
        """Dispatch a POST to its route."""
        path = urllib.parse.urlparse(self.path).path
        route = _POST_ROUTES.get(path)
        if route is None:
            self.send_json({"ok": False, "error": "POST endpoint not found"}, status=404)
            return
        route(self)

    def do_GET(self) -> None:
        """GET: Host/auth/rate-limit guards, then probes, the API, llms.txt or static files."""
        if self._reject_bad_host():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        probe = _PROBE_ROUTES.get(path)
        if probe is not None:  # exempt from read-auth and rate limiting (Host allowlist still applies)
            probe(self)
            return
        if self._reject_unauthenticated_read(path) or self._reject_rate_limited(path):
            return
        if path.startswith("/api/"):
            self._get_api(path, urllib.parse.parse_qs(parsed.query))
        elif path in _static.LLMS_PATHS:
            _static.serve_llms(self, path)
        else:
            _static.serve_static(self, path)

    def _get_api(self, path: str, query: dict[str, list[str]]) -> None:
        """Run an API route, mapping errors to JSON responses."""
        try:
            self.handle_api(path, query)
        except BadRequest as exc:
            self.send_json({"ok": False, "error": str(exc)}, status=400)
        except (BrokenPipeError, ConnectionResetError):
            _log.debug("client disconnected during %s", path)
        except Exception as exc:  # noqa: BLE001 - last-resort boundary: log, answer 500 without details
            self._internal_error(exc)

    def handle_api(self, path: str, query: dict[str, list[str]]) -> None:
        """Dispatch a GET /api/* request to its route."""
        route = _GET_ROUTES.get(path)
        if route is None:
            self.send_json({"ok": False, "error": "API endpoint not found"}, status=404)
            return
        route(self, query)

    # ---- static (kept as methods for embedders and tests) -----------------------------------------------
    def _static_root(self, path: str) -> tuple[Path, str, bool]:
        """Map a URL path to (root directory, path relative to it, is_generated)."""
        return _static.static_root(self, path)

    def serve_file(self, file_path: Path) -> None:
        """Send a file from disk with a guessed content type."""
        _static.serve_file(self, file_path)
