"""Server lifecycle: the draining ThreadingHTTPServer, signal handling, graceful stop and ``run_server``."""

from __future__ import annotations

import os
import secrets
import signal
import sys
import threading
import time
from collections.abc import Callable
from http.server import ThreadingHTTPServer
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.core.paths import resolve_paths
from knowledge_portal.http.handler import PortalRequestHandler
from knowledge_portal.http.security import _is_loopback_host, _require_auth_mode, resolve_startup_token
from knowledge_portal.http.sse import _SHUTDOWN
from knowledge_portal.http.telemetry import _sample_cpu_pct, mark_server_start

_log = get_logger(__name__)


def _say(message: str, *, err: bool = False) -> None:
    """Write an operator-facing line to stdout (or stderr) and flush."""
    stream = sys.stderr if err else sys.stdout
    stream.write(message + "\n")
    stream.flush()


class _PortalServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that counts in-flight requests so shutdown can drain them."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._inflight = 0
        self._inflight_cv = threading.Condition()

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        """Handle one request, tracking it as in flight."""
        with self._inflight_cv:
            self._inflight += 1
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self._inflight_cv:
                self._inflight -= 1
                self._inflight_cv.notify_all()

    def wait_idle(self, timeout: float) -> bool:
        """Wait until no request is in flight; False if `timeout` seconds elapsed first."""
        deadline = time.monotonic() + timeout
        with self._inflight_cv:
            while self._inflight > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._inflight_cv.wait(remaining)
        return True


def _shutdown_timeout() -> float:
    """Seconds to wait for in-flight requests on shutdown (PORTAL_SHUTDOWN_TIMEOUT_S, default 10)."""
    try:
        return max(0.0, float(os.environ.get("PORTAL_SHUTDOWN_TIMEOUT_S", "10")))
    except ValueError:
        return 10.0


def _install_signal_handlers(server: ThreadingHTTPServer) -> Callable[[], None]:
    """Route SIGTERM/SIGINT to a graceful stop. Returns a function restoring the old handlers."""
    if threading.current_thread() is not threading.main_thread():
        return lambda: None
    previous: dict[int, Any] = {}

    def _handler(signum: int, _frame: Any) -> None:
        if _SHUTDOWN.is_set():
            os._exit(1)  # second signal: stop waiting
        _SHUTDOWN.set()
        _say(f"\nReceived signal {signum}, shutting down gracefully...")
        threading.Thread(target=server.shutdown, daemon=True).start()

    for name in ("SIGTERM", "SIGINT"):
        sig = getattr(signal, name, None)
        if sig is not None:
            previous[sig] = signal.signal(sig, _handler)

    def _restore() -> None:
        for sig, old in previous.items():
            signal.signal(sig, old)

    return _restore


def _graceful_stop(server: Any, timeout: float) -> None:
    """Close the listener, drain in-flight requests, let a rebuild finish and stop the sandbox pool."""
    server.server_close()  # stop accepting; SSE loops already end via _SHUTDOWN
    drained = server.wait_idle(timeout) if hasattr(server, "wait_idle") else True
    deadline = time.monotonic() + timeout
    while PortalRequestHandler._rebuild_lock.locked() and time.monotonic() < deadline:
        time.sleep(0.1)  # let a running rebuild finish writing its data files
    try:
        from knowledge_portal.codemode_sandbox import shutdown_pool

        shutdown_pool()
    except Exception:  # noqa: BLE001 - best effort during exit: never block shutdown on the sandbox pool
        _log.warning("sandbox pool shutdown failed", exc_info=True)
    if not drained:
        _say("Shutdown timeout reached; abandoning in-flight requests.")


def _ensure_token(host: str) -> str | None:
    """Set PORTAL_API_TOKEN when the bind/auth mode requires one; return the freshly generated token, if any."""
    generated = resolve_startup_token(host, os.environ)
    if generated:
        os.environ["PORTAL_API_TOKEN"] = generated
    if _require_auth_mode() == "all" and not os.environ.get("PORTAL_API_TOKEN"):
        generated = generated or secrets.token_urlsafe(32)
        os.environ["PORTAL_API_TOKEN"] = generated
    return generated


def _announce(host: str, port: int, ui_dir: Any, data_dir: Any, generated: str | None) -> None:
    """Print the startup banner, token notice and non-loopback warning."""
    _say(f"Knowledge Portal running on http://{host}:{port}/dashboard.html")
    _say(f"  UI: {ui_dir}\n  Data: {data_dir}")
    if not (data_dir / "graph.json").is_file():
        _say("  No data yet: run `knowledge-portal scan <project>` (the dashboard shows an empty state until then).")
    if generated:
        _say(
            "API token required for mutating requests"
            + (" and all reads (PORTAL_REQUIRE_AUTH=all)" if _require_auth_mode() == "all" else "")
            + ".\n"
            f"  Token (shown once): {generated}\n"
            "  Send it as 'X-Portal-Token: <token>' or 'Authorization: Bearer <token>'. "
            "Set PORTAL_API_TOKEN to choose your own or PORTAL_READ_ONLY=1 to disable mutations."
        )
    if not _is_loopback_host(host) and _require_auth_mode() != "all":
        _say(
            "WARNING: bound to a non-loopback address with read access open: anyone who can reach this port can "
            "read the generated code-structure data. Set PORTAL_REQUIRE_AUTH=all (and PORTAL_API_TOKEN) to require "
            "a token for every request except /healthz, /readyz and static UI files.",
            err=True,
        )


def run_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    template_dir: str | os.PathLike[str] | None = None,
    project_dir: str | os.PathLike[str] | None = None,
    data_dir: str | os.PathLike[str] | None = None,
) -> None:
    """Serve the UI from ``template_dir`` (default: packaged UI) and generated data from the resolved data dir."""
    paths = resolve_paths(project_dir=project_dir, data_dir=data_dir, ui_dir=template_dir)
    PortalRequestHandler.template_dir = paths.ui_dir
    PortalRequestHandler.data_dir = paths.data_dir
    PortalRequestHandler.project_dir = paths.project_dir

    mark_server_start()
    generated = _ensure_token(host)
    _sample_cpu_pct()
    _SHUTDOWN.clear()
    server = _PortalServer((host, port), PortalRequestHandler)
    _announce(host, port, paths.ui_dir, paths.data_dir, generated)
    restore = _install_signal_handlers(server)
    try:
        server.serve_forever()
    finally:
        restore()
        _say("Stopping server...")
        _graceful_stop(server, _shutdown_timeout())
