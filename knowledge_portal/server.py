"""
Knowledge Portal Standalone Threading HTTP & SSE Server
Serves the portal web application, static vendor assets, and provides REST/SSE APIs.
Zero external runtime dependencies (Python standard library only).
"""

import hmac
import ipaddress
import json
import mimetypes
import os
import secrets
import shutil
import signal
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from knowledge_portal.core.gitsafe import safe_git_ref
from knowledge_portal.core.paths import portal_dir_for, resolve_paths, resolve_ui_dir
from knowledge_portal.core.ratelimit import TokenBucketLimiter, limiter_from_env, retry_after_header

mimetypes.add_type("application/wasm", ".wasm")

_DENY_PARTS = {".git", ".hg", ".svn", "__pycache__", "frozen"}
_DENY_SUFFIXES = (
    ".key",
    ".pem",
    ".p12",
    ".pfx",
    ".sqlite",
    ".db",
    ".crt",
    ".jks",
    ".keystore",
    ".kdbx",
    ".tfstate",
)
_DENY_BASENAMES = frozenset({"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"})
_TEXT_EXTENSIONS = frozenset(
    {
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".vue",
        ".sql",
        ".yml",
        ".yaml",
        ".json",
        ".md",
        ".txt",
        ".toml",
        ".cfg",
        ".ini",
        ".html",
        ".css",
        ".go",
        ".rs",
        ".java",
        ".kt",
        ".rb",
        ".php",
        ".cs",
        ".sh",
        ".proto",
        ".graphql",
        ".tf",
    }
)
_TEXT_BASENAMES = frozenset({"dockerfile", "makefile", "readme", "license"})
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_POST_BYTES = 64 * 1024
MAX_SSE_CLIENTS = 16
_SSE_SLOTS = threading.BoundedSemaphore(MAX_SSE_CLIENTS)
_SHUTDOWN = threading.Event()  # set on SIGTERM/SIGINT; SSE loops end so the server can exit
_SERVER_START_TIME = time.time()
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_WILDCARD_HOSTS = frozenset({"", "0.0.0.0", "::"})  # nosec B104

PORTAL_CSP = (
    "default-src 'self'; script-src 'self' blob: 'wasm-unsafe-eval'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; "
    "connect-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'self'; "
    "frame-ancestors 'self'; form-action 'self'"
)
_PREV_CPU_SAMPLE: tuple[int, int] | None = None


class BadRequest(ValueError):
    """Raised for invalid client input; mapped to a 400 JSON response."""


def _qint(query: dict, name: str, default: int, lo: int, hi: int) -> int:
    """Parse an integer query parameter, clamped to [lo, hi]; invalid input raises BadRequest."""
    raw = query.get(name, [""])[0]
    return _clamp_int(raw, name, default, lo, hi)


def _clamp_int(raw: object, name: str, default: int, lo: int, hi: int) -> int:
    if raw is None or raw == "" or isinstance(raw, bool):
        return default
    try:
        val = int(str(raw).strip()) if not isinstance(raw, int) else raw
    except (ValueError, TypeError):
        raise BadRequest(f"Invalid integer for '{name}'") from None
    return max(lo, min(val, hi))


def _is_loopback_host(host: str) -> bool:
    h = host.strip("[]").lower()
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def resolve_startup_token(host: str, environ: "os._Environ[str] | dict[str, str]") -> str | None:
    """Return a freshly generated API token when binding non-loopback in writable mode without a token."""
    if _is_loopback_host(host):
        return None
    if environ.get("PORTAL_READ_ONLY", "0") == "1" or environ.get("PORTAL_API_TOKEN", ""):
        return None
    return secrets.token_urlsafe(32)


def _split_host(header: str) -> str:
    """Extract the lower-cased hostname (no port) from a Host header value."""
    h = header.strip().lower()
    if h.startswith("["):
        end = h.find("]")
        return h[1:end] if end > 0 else h
    if h.count(":") == 1:
        return h.split(":", 1)[0]
    return h


def _split_env_list(name: str) -> list[str]:
    return [x.strip() for x in os.environ.get(name, "").split(",") if x.strip()]


def _part_violations(parts: list[str]) -> bool:
    for part in parts:
        if part in ("..", "") or part.startswith(".") or part in _DENY_PARTS:
            return True
    return False


def safe_resolve_under(base_dir: Path, rel_path: str, url_encoded: bool = False) -> Path | None:
    """Resolve rel_path strictly inside base_dir, rejecting traversal and sensitive files.

    Set url_encoded=True only for raw URL paths (decoded exactly once). Values that
    already went through query/JSON decoding must not be decoded again.
    """
    if not rel_path or "\x00" in rel_path:
        return None
    once = urllib.parse.unquote(rel_path)
    if "\x00" in once:
        return None
    # Reject dangerous shapes in both the raw and the once-decoded form (covers %2e%2e style input).
    for variant in {rel_path, once}:
        parts = [p for p in variant.replace("\\", "/").split("/") if p not in ("", ".")]
        if not parts or _part_violations(parts):
            return None
        if "/".join(parts).lower().endswith(_DENY_SUFFIXES) or parts[-1].lower() in _DENY_BASENAMES:
            return None
    cleaned = (once if url_encoded else rel_path).replace("\\", "/").lstrip("/")
    if not cleaned:
        return None
    try:
        base_resolved = base_dir.resolve()
        candidate = (base_resolved / cleaned).resolve()
        if not candidate.is_relative_to(base_resolved):
            return None
        rel_parts = list(candidate.relative_to(base_resolved).parts)
        if _part_violations(rel_parts) or candidate.name.lower() in _DENY_BASENAMES:
            return None
        if str(candidate).lower().endswith(_DENY_SUFFIXES):
            return None
        return candidate
    except (OSError, ValueError):
        return None


def is_text_file_allowed(path: Path) -> bool:
    """Extension/basename allowlist for file-reading APIs (not used for template assets)."""
    name = path.name.lower()
    return path.suffix.lower() in _TEXT_EXTENSIONS or name in _TEXT_BASENAMES


def safe_resolve_text_file(base_dir: Path, rel_path: str) -> Path | None:
    """safe_resolve_under plus the text-file allowlist; used by /api/file and read_doc."""
    target = safe_resolve_under(base_dir, rel_path)
    if target is None or not is_text_file_allowed(target):
        return None
    return target


def _sample_cpu_pct() -> float:
    global _PREV_CPU_SAMPLE
    cpu_pct = 0.0
    try:
        with open("/proc/stat", "r", encoding="utf-8") as f:
            parts = [int(x) for x in f.readline().split()[1:8]]
        idle = parts[3] + parts[4]
        total = sum(parts)
        if _PREV_CPU_SAMPLE is not None:
            prev_idle, prev_total = _PREV_CPU_SAMPLE
            dt = total - prev_total
            di = idle - prev_idle
            if dt > 0:
                cpu_pct = round(100.0 * (1.0 - di / dt), 1)
        _PREV_CPU_SAMPLE = (idle, total)
    except OSError:
        pass
    return cpu_pct


def get_template_dir() -> Path:
    """Packaged UI directory (read-only). Kept for backward compatibility; see core.paths.resolve_ui_dir."""
    return resolve_ui_dir()


class PortalRequestHandler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".wasm": "application/wasm"}
    template_dir = get_template_dir()  # UI directory (read-only static files)
    data_dir: Path | None = None  # generated data; None -> legacy "<template_dir>/data" (embedders/tests)
    project_dir = Path.cwd()

    def _data_dir(self) -> Path:
        return self.data_dir if self.data_dir is not None else self.template_dir / "data"

    def _portal_dir(self) -> Path:
        return portal_dir_for(self._data_dir())

    def log_message(self, format: str, *args) -> None:
        if os.environ.get("PORTAL_ACCESS_LOG", "1") == "1":
            entry = {
                "ts": round(time.time(), 3),
                "client": self.client_address[0] if self.client_address else "-",
                "method": getattr(self, "command", "-"),
                "path": getattr(self, "path", "-"),
                "msg": format % args if args else format,
            }
            print(json.dumps(entry), flush=True)

    def send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        csp = os.environ.get("PORTAL_CSP", PORTAL_CSP)
        if csp:
            self.send_header("Content-Security-Policy", csp)

    def send_cors_headers(self) -> None:
        """No CORS headers by default; echo Origin only when listed in PORTAL_CORS_ORIGINS."""
        allowed = _split_env_list("PORTAL_CORS_ORIGINS")
        if allowed:
            self.send_header("Vary", "Origin")
            origin = self.headers.get("Origin", "") if self.headers else ""
            # Echo the configured value, never the request header itself (no header injection path).
            match = next((o for o in allowed if o == origin), None) if origin else None
            if match:
                self.send_header("Access-Control-Allow-Origin", match)
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Portal-Token")
        self.send_security_headers()

    def _allowed_hosts(self) -> set[str] | None:
        """Return the Host allowlist, or None when the check is disabled ('*')."""
        extra = {h.lower() for h in _split_env_list("PORTAL_ALLOWED_HOSTS")}
        if "*" in extra:
            return None
        allowed = set(_LOOPBACK_HOSTS) | extra
        try:
            bound = str(self.server.server_address[0])  # type: ignore[index]
        except (AttributeError, IndexError, TypeError):
            bound = ""
        if bound not in _WILDCARD_HOSTS:
            allowed.add(bound.lower())
        return allowed

    def _host_ok(self) -> bool:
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
        if os.environ.get("PORTAL_READ_ONLY", "0") == "1":
            return False, 403, "Portal is running in read-only mode"
        expected = os.environ.get("PORTAL_API_TOKEN", "")
        if expected and not self._token_matches(expected):
            return False, 401, "Unauthorized"
        return True, 200, "OK"

    def _token_matches(self, expected: str) -> bool:
        token = self.headers.get("X-Portal-Token", "")
        if not token:
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                token = auth[7:].strip()
        return bool(token) and hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8"))

    def _reject_unauthenticated_read(self, path: str) -> bool:
        """PORTAL_REQUIRE_AUTH=all: send 401 and return True when a read lacks a valid token."""
        if _require_auth_mode() != "all" or _is_public_read(path):
            return False
        expected = os.environ.get("PORTAL_API_TOKEN", "")
        if expected and self._token_matches(expected):
            return False
        self.send_response(401)
        self.send_cors_headers()
        self.send_header("WWW-Authenticate", 'Bearer realm="knowledge-portal"')
        body = json.dumps({"ok": False, "error": "Unauthorized"}).encode("utf-8")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if getattr(self, "command", "") != "HEAD":
            self.wfile.write(body)
        return True

    def _reject_rate_limited(self, path: str) -> bool:
        """Send 429 + Retry-After and return True when the client exceeded the limit for `path`."""
        if path not in _RATE_LIMITED_PATHS:
            return False
        limiter = _get_limiter()
        if limiter is None:
            return False
        client = str(self.client_address[0]) if self.client_address else "-"
        allowed, retry = limiter.acquire(client)
        if allowed:
            return False
        body = json.dumps({"ok": False, "error": "Too many requests", "retry_after": retry_after_header(retry)}).encode(
            "utf-8"
        )
        self.send_response(429)
        self.send_cors_headers()
        self.send_header("Retry-After", retry_after_header(retry))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if getattr(self, "command", "") != "HEAD":
            self.wfile.write(body)
        return True

    def _log_error(self, exc: BaseException) -> None:
        entry = {
            "ts": round(time.time(), 3),
            "level": "error",
            "method": getattr(self, "command", "-"),
            "path": getattr(self, "path", "-"),
            "error": f"{type(exc).__name__}: {exc}",
        }
        print(json.dumps(entry), file=sys.stderr, flush=True)

    def _internal_error(self, exc: BaseException) -> None:
        self._log_error(exc)
        try:
            self.send_json({"ok": False, "error": "Internal server error"}, status=500)
        except OSError:
            pass

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_OPTIONS(self) -> None:
        if self._reject_bad_host():
            return
        self.send_response(200)
        self.send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    _rebuild_lock = threading.Lock()
    _rebuild_state: dict[str, object] = {
        "rebuilding": False,
        "phase": "idle",
        "processed": 0,
        "total": 4,
        "percent": 0,
        "message": "Idle",
    }

    def _run_background_rebuild(self) -> None:
        try:
            from knowledge_portal.orchestrator import run_portal_rebuild

            data_dir = self._data_dir()
            PortalRequestHandler._rebuild_state.update(
                {
                    "rebuilding": True,
                    "phase": "scan",
                    "processed": 1,
                    "percent": 25,
                    "message": "Running 3-Wave parallel portal rebuild...",
                }
            )
            summary = run_portal_rebuild(
                self.project_dir,
                data_dir,
                portal_dir=self._portal_dir(),
                use_cache=True,
                parallel=True,
                emit_js=False,
            )
            PortalRequestHandler._rebuild_state.update(
                {
                    "rebuilding": False,
                    "phase": "done",
                    "processed": 4,
                    "percent": 100,
                    "message": f"Rebuild complete ({summary.get('elapsed_sec', 0)}s)",
                }
            )
        except Exception as exc:
            self._log_error(exc)
            PortalRequestHandler._rebuild_state.update(
                {"rebuilding": False, "phase": "error", "message": "Rebuild failed (see server log)"}
            )
        finally:
            invalidate_engine_cache()
            if PortalRequestHandler._rebuild_lock.locked():
                PortalRequestHandler._rebuild_lock.release()

    def _read_json_body(self) -> dict | None:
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

    def do_POST(self) -> None:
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
        except Exception as exc:
            self._internal_error(exc)

    def _handle_post(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        route = _POST_ROUTES.get(path)
        if route is None:
            self.send_json({"ok": False, "error": "POST endpoint not found"}, status=404)
            return
        route(self)

    def do_GET(self) -> None:
        if self._reject_bad_host():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        probe = _PROBE_ROUTES.get(path)
        if probe is not None:  # exempt from read-auth and rate limiting (Host allowlist still applies)
            probe(self)
            return
        if self._reject_unauthenticated_read(path) or self._reject_rate_limited(path):
            return

        if path.startswith("/api/"):
            try:
                self.handle_api(path, query)
            except BadRequest as exc:
                self.send_json({"ok": False, "error": str(exc)}, status=400)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                self._internal_error(exc)
            return

        if path in ("/llms.txt", "/llms-full.txt"):
            fname = path.lstrip("/")
            candidate = self._portal_dir() / fname
            if not candidate.is_file():
                self.send_json(
                    {"ok": False, "error": f"{fname} has not been generated (run a scan or rebuild first)"}, status=404
                )
                return
            if candidate.is_file():
                data = candidate.read_bytes()
                self.send_response(200)
                self.send_cors_headers()
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

        if path == "/" or path == "/index.html":
            path = "/dashboard.html"

        root, rel, generated = self._static_root(path)
        target = safe_resolve_under(root, rel, url_encoded=True)
        if target and target.exists() and target.is_file():
            self.serve_file(target)
            return

        if generated and target and target.suffix.lower() == ".js":
            stub = b"/* optional offline wrapper omitted in HTTP mode */\n"
            self.send_response(200)
            self.send_cors_headers()
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(stub)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(stub)
            return

        if generated:
            self.send_json(
                {
                    "ok": False,
                    "error": "No generated portal data at this URL. Run `knowledge-portal scan <project>` first.",
                    "hint": "knowledge-portal scan",
                },
                status=404,
            )
            return

        self.send_error(404, "File not found")

    def _static_root(self, path: str) -> tuple[Path, str, bool]:
        """Map a URL path to (root directory, path relative to it, is_generated).

        /data/* and /views/data/* are generated per project and come from the data directory;
        everything else is the read-only packaged UI.
        """
        if path.startswith("/data/"):
            return self._data_dir(), path[len("/data") :], True
        if path.startswith("/views/data/"):
            return self._portal_dir() / "views" / "data", path[len("/views/data") :], True
        if path.startswith("/views/"):
            # Generated views (e.g. `knowledge-portal floorplan`) overlay the packaged ones.
            overlay = self._portal_dir() / "views"
            candidate = safe_resolve_under(overlay, path[len("/views") :], url_encoded=True)
            if candidate is not None and candidate.is_file():
                return overlay, path[len("/views") :], False
        return self.template_dir, path, False

    def serve_file(self, file_path: Path) -> None:
        content_type = self.guess_type(str(file_path))
        try:
            data = file_path.read_bytes()
            self.send_response(200)
            self.send_cors_headers()
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except Exception as exc:
            self._log_error(exc)
            self.send_error(500, "Error reading file")

    def handle_api(self, path: str, query: dict) -> None:
        route = _GET_ROUTES.get(path)
        if route is None:
            self.send_json({"ok": False, "error": "API endpoint not found"}, status=404)
            return
        route(self, query)

    def send_json(self, data: object, status: int = 200) -> None:
        content = json.dumps(data, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if getattr(self, "command", "") != "HEAD":
            self.wfile.write(content)


def _compute_graph_stats(gdata: dict) -> dict[str, object]:
    """Real graph statistics: orphans are nodes without edges; top_connected ranks nodes by degree."""
    nodes = [n for n in gdata.get("nodes", []) if isinstance(n, dict)]
    edges = [e for e in (gdata.get("edges") or gdata.get("links") or []) if isinstance(e, dict)]
    degree: dict[str, int] = {}
    for e in edges:
        for end in (e.get("source"), e.get("target")):
            if end is not None:
                degree[str(end)] = degree.get(str(end), 0) + 1
    labels = {str(n.get("id")): n for n in nodes if n.get("id") is not None}
    orphans = sum(1 for n in nodes if degree.get(str(n.get("id")), 0) == 0)
    ranked = sorted(degree.items(), key=lambda kv: (-kv[1], kv[0]))
    top = []
    for nid, deg in ranked:
        if nid not in labels:
            continue
        n = labels[nid]
        top.append(
            {
                "id": nid,
                "name": n.get("label") or n.get("name") or nid,
                "label": n.get("label") or n.get("name") or nid,
                "path": n.get("path"),
                "degree": deg,
            }
        )
        if len(top) >= 10:
            break
    return {
        "total_files": len({n.get("path") for n in nodes}),
        "total_words": sum(int(n["words"]) for n in nodes if isinstance(n.get("words"), (int, float))),
        "total_nodes": len(nodes),
        "total_edges": len(edges),
        "communities": len({n.get("community") for n in nodes}),
        "orphan_count": orphans,
        "top_connected": top,
    }


# ---------------------------------------------------------------------------
# Engine cache: one PortalMcpEngine per (project_dir, data_dir), shared by all request threads.
#
# Thread-safety: the engine is used read-only. Its only mutable state is the `_load_json` memo dict
# (idempotent inserts of freshly parsed JSON, atomic under the GIL, worst case a file is parsed twice)
# and FtsSearchEngine, which guards its sqlite connection with its own lock. Handlers never mutate
# returned data. The cache is invalidated when the data directory changes (cheap fingerprint, checked
# at most once per _ENGINE_TTL_SEC) and explicitly after a background rebuild.
# ---------------------------------------------------------------------------
_ENGINE_TTL_SEC = 1.0
_ENGINE_LOCK = threading.Lock()
_ENGINE_CACHE: dict[tuple[str, str], tuple[Any, tuple[int, int], float]] = {}


def _data_fingerprint(data_dir: Path) -> tuple[int, int]:
    """(file count, max mtime_ns) over the data dir and the optional sibling views/data dir."""
    count, newest = 0, 0
    for d in (data_dir, portal_dir_for(data_dir) / "views" / "data"):
        try:
            with os.scandir(d) as it:
                for entry in it:
                    try:
                        st = entry.stat()
                    except OSError:
                        continue
                    count += 1
                    newest = max(newest, st.st_mtime_ns)
        except OSError:
            continue
    return count, newest


def get_engine(project_dir: Path, data_dir: Path) -> Any:
    """Return the shared PortalMcpEngine for these dirs, rebuilding it if the data changed."""
    from knowledge_portal.mcp_server import PortalMcpEngine

    key = (str(project_dir), str(data_dir))
    now = time.monotonic()
    with _ENGINE_LOCK:
        hit = _ENGINE_CACHE.get(key)
        if hit is not None and now - hit[2] < _ENGINE_TTL_SEC:
            return hit[0]
        fp = _data_fingerprint(data_dir)
        if hit is not None and hit[1] == fp:
            _ENGINE_CACHE[key] = (hit[0], fp, now)
            return hit[0]
        eng = PortalMcpEngine(project_dir, data_dir)
        _ENGINE_CACHE[key] = (eng, fp, now)
        return eng


def invalidate_engine_cache() -> None:
    with _ENGINE_LOCK:
        _ENGINE_CACHE.clear()


def _engine(h: PortalRequestHandler) -> Any:
    return get_engine(h.project_dir, h._data_dir())


# ---------------------------------------------------------------------------
# Declarative GET routes that map query params to one PortalMcpEngine method call.
# ---------------------------------------------------------------------------
_TRUE = frozenset({"1", "true", "yes"})


class _P:
    """Query-param spec: kind is 'str', 'int' or 'bool'."""

    def __init__(
        self,
        kind: str,
        name: str,
        default: Any,
        kwarg: str | None = None,
        lo: int = 0,
        hi: int = 0,
        truthy: frozenset[str] = _TRUE,
    ) -> None:
        self.kind, self.name, self.default, self.kwarg = kind, name, default, kwarg or name
        self.lo, self.hi, self.truthy = lo, hi, truthy

    def read(self, query: dict) -> Any:
        if self.kind == "int":
            return _qint(query, self.name, self.default, self.lo, self.hi)
        raw = query.get(self.name, [self.default if self.kind == "str" else "0"])[0]
        return raw in self.truthy if self.kind == "bool" else raw


def _s(name: str, default: str = "", kwarg: str | None = None) -> _P:
    return _P("str", name, default, kwarg)


def _i(name: str, default: int, lo: int, hi: int, kwarg: str | None = None) -> _P:
    return _P("int", name, default, kwarg, lo, hi)


def _b(name: str, truthy: frozenset[str] = _TRUE) -> _P:
    return _P("bool", name, False, truthy=truthy)


_DETAIL = _s("detail", "full")
_ENGINE_GET: dict[str, tuple[str, tuple[_P, ...]]] = {
    "/api/context-pack": ("context_pack", (_s("q", "", "topic"), _i("max_tokens", 4000, 1, 20000))),
    "/api/impact": ("impact", (_s("target"), _i("depth", 3, 1, 5, "max_depth"))),
    "/api/health-audit": ("health_audit", ()),
    "/api/call-graph": ("call_graph", (_s("symbol"),)),
    "/api/ownership": ("ownership", ()),
    "/api/invariants": ("invariants", ()),
    "/api/config-matrix": ("config_matrix", (_b("drift_only", frozenset({"1", "true"})),)),
    "/api/iac-topology": ("iac_topology", ()),
    "/api/ai-registry": ("ai_registry", ()),
    "/api/compliance": ("compliance_posture", (_s("framework", "all"),)),
    "/api/cve-report": ("cve_report", ()),
    "/api/dead-code": ("dead_code", ()),
    "/api/quality-telemetry": ("quality_telemetry", ()),
    "/api/git-dag": ("git_dag", (_b("refresh"),)),
    "/api/adr-graph": ("adr_graph", (_s("domain"), _s("status"))),
    "/api/mission-control": ("mission_control", (_b("refresh"),)),
    "/api/module-cards": ("module_cards", ()),
    "/api/agent-instructions-audit": ("agent_instructions_audit", (_DETAIL,)),
    "/api/sarif-findings": ("sarif_findings", (_s("tool"), _s("severity"), _DETAIL)),
    "/api/vertical-slices": ("vertical_slice", (_s("query"), _s("layer", "all"), _DETAIL)),
    "/api/async-topology": ("async_topology", (_s("kind", "all"), _s("query"), _DETAIL)),
}


def _make_engine_route(method: str, params: tuple[_P, ...]) -> Callable[[PortalRequestHandler, dict], None]:
    def route(h: PortalRequestHandler, query: dict) -> None:
        kwargs = {p.kwarg: p.read(query) for p in params}
        h.send_json(getattr(_engine(h), method)(**kwargs))

    return route


# ---------------------------------------------------------------------------
# GET routes with bespoke logic.
# ---------------------------------------------------------------------------
def _api_stats(h: PortalRequestHandler, query: dict) -> None:
    data_file = h._data_dir() / "graph.json"
    empty_stats: dict[str, object] = {
        "total_files": 0,
        "total_words": 0,
        "total_nodes": 0,
        "total_edges": 0,
        "communities": 0,
        "orphan_count": 0,
        "top_connected": [],
    }
    if data_file.exists():
        try:
            h.send_json(_compute_graph_stats(json.loads(data_file.read_text(encoding="utf-8"))))
            return
        except (OSError, ValueError, AttributeError, TypeError):
            pass
    h.send_json(empty_stats)


def _api_tree(h: PortalRequestHandler, query: dict) -> None:
    scope = query.get("scope", ["docs"])[0]
    allowed_exts = (
        {".py", ".ts", ".tsx", ".js", ".jsx", ".vue", ".sql", ".yml", ".yaml", ".json", ".md"}
        if scope == "code"
        else {".md"}
    )
    tree = []
    for item in sorted(h.project_dir.iterdir(), key=lambda x: x.name):
        if item.name.startswith(".") or item.name in ("venv", "__pycache__", "node_modules", "dist", "build", "frozen"):
            continue
        if item.is_dir():
            children = []
            for child in sorted(item.rglob("*")):
                if not child.is_file() or child.suffix.lower() not in allowed_exts:
                    continue
                if any(p in _DENY_PARTS or p.startswith(".") for p in child.parts):
                    continue
                children.append(
                    {
                        "name": str(child.relative_to(item)).replace("\\", "/") if scope == "code" else child.name,
                        "type": "file",
                        "path": str(child.relative_to(h.project_dir)).replace("\\", "/"),
                    }
                )
                if len(children) >= 300:
                    break
            if children:
                tree.append({"name": item.name, "type": "directory", "children": children})
    h.send_json(tree)


def _api_live_events(h: PortalRequestHandler, query: dict) -> None:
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
        except Exception:
            pass
    finally:
        _SSE_SLOTS.release()


def _api_telemetry(h: PortalRequestHandler, query: dict) -> None:
    disk_pct, disk_free_gb = 0.0, 0.0
    try:
        du = shutil.disk_usage(str(h.project_dir))
        if du.total > 0:
            disk_pct = round(100.0 * du.used / du.total, 1)
            disk_free_gb = round(du.free / (1024**3), 1)
    except Exception:
        pass
    mem_total_mb, mem_used_mb, mem_pct = 0, 0, 0.0
    try:
        info: dict[str, int] = {}
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k.strip()] = int(v.strip().split()[0])
        tk = info.get("MemTotal", 0)
        ak = info.get("MemAvailable", info.get("MemFree", 0))
        if tk > 0:
            mem_total_mb = round(tk / 1024)
            mem_used_mb = round((tk - ak) / 1024)
            mem_pct = round(100.0 * (tk - ak) / tk, 1)
    except Exception:
        pass
    h.send_json(
        {
            "timestamp": time.time(),
            "mode": "standalone",
            "host": {
                "cpu_pct": _sample_cpu_pct(),
                "mem_pct": mem_pct,
                "mem_used_mb": mem_used_mb,
                "mem_total_mb": mem_total_mb,
                "disk_pct": disk_pct,
                "disk_free_gb": disk_free_gb,
                "uptime_sec": int(time.time() - _SERVER_START_TIME),
            },
            "watcher": {"active": False, "last_sync": 0.0, "domains": {}},
            "rebuild": dict(PortalRequestHandler._rebuild_state),
            "scan": {"ast_scan": "Static", "llm_scan": "Static"},
            "backend": {"reachable": False},
        }
    )


def _api_rebuild_status(h: PortalRequestHandler, query: dict) -> None:
    h.send_json(PortalRequestHandler._rebuild_state)


def _api_meta_head(h: PortalRequestHandler, query: dict) -> None:
    _live_status(h, head_only=True)


def _api_live_status(h: PortalRequestHandler, query: dict) -> None:
    _live_status(h, head_only=False)


def _live_status(h: PortalRequestHandler, head_only: bool) -> None:
    from datetime import datetime, timezone

    from knowledge_portal.core.freshness import get_git_branch, get_git_head_sha

    git_sha = get_git_head_sha(h.project_dir, use_cache=True, ttl_sec=10.0)
    git_branch = get_git_branch(h.project_dir, use_cache=True, ttl_sec=10.0)
    server_time = datetime.now(timezone.utc).isoformat()
    if head_only:
        h.send_json({"git_head_sha": git_sha, "git_branch": git_branch, "server_time": server_time})
        return
    data_dir = h._data_dir()
    domains: dict[str, float] = {}
    if data_dir.is_dir():
        for jf in sorted(data_dir.glob("*.json")):
            try:
                domains[jf.stem] = round(jf.stat().st_mtime, 3)
            except OSError:
                pass
    last_sync = max(domains.values()) if domains else 0.0
    h.send_json(
        {
            "active": False,
            "git_head_sha": git_sha,
            "git_branch": git_branch,
            "server_time": server_time,
            "last_sync": last_sync,
            "domains": domains,
        }
    )


def _api_search(h: PortalRequestHandler, query: dict) -> None:
    from knowledge_portal.indexer.fts_engine import FtsSearchEngine

    q = query.get("q", [""])[0]
    expand = query.get("expand", ["0"])[0] in ("1", "true", "yes")
    lim = _qint(query, "limit", 30, 1, 50)
    engine = FtsSearchEngine(h._data_dir())
    h.send_json(engine.search(q, limit=lim, expand_graph=expand))


def _api_arch_diff(h: PortalRequestHandler, query: dict) -> None:
    from knowledge_portal.generators.arch_health import generate_arch_diff

    diff_file = h._data_dir() / "arch-diff.json"
    if diff_file.exists():
        h.send_json(json.loads(diff_file.read_text(encoding="utf-8")))
    else:
        h.send_json(generate_arch_diff(h._data_dir()))


def _api_endpoints(h: PortalRequestHandler, query: dict) -> None:
    from knowledge_portal.generators.api_catalog import generate_api_catalog

    ep_file = h._data_dir() / "api-catalog.json"
    if ep_file.exists():
        h.send_json(json.loads(ep_file.read_text(encoding="utf-8")))
    else:
        h.send_json(generate_api_catalog(h.project_dir, h._data_dir()))


def _api_backlinks(h: PortalRequestHandler, query: dict) -> None:
    target_p = query.get("path", [""])[0].replace("\\", "/").lower()
    backlinks: list[dict[str, str]] = []
    graph_file = h._data_dir() / "graph.json"
    if target_p and graph_file.exists():
        try:
            g = json.loads(graph_file.read_text(encoding="utf-8"))
            stem = target_p.rsplit(".", 1)[0]
            seen_src: set[str] = set()
            for e in g.get("edges") or g.get("links") or []:
                if not isinstance(e, dict):
                    continue
                t = str(e.get("target", "")).replace("\\", "/").lower()
                s = str(e.get("source", "")).replace("\\", "/")
                if s and s not in seen_src and (t == target_p or t.endswith(target_p) or stem in t):
                    seen_src.add(s)
                    backlinks.append({"source": s, "relation": str(e.get("relation") or e.get("type") or "imports")})
        except Exception:
            pass
    h.send_json({"path": target_p, "count": len(backlinks), "backlinks": backlinks[:50]})


def _api_audit_report(h: PortalRequestHandler, query: dict) -> None:
    from knowledge_portal.generators.audit_report import render_markdown_report, render_sarif_report

    fmt = query.get("format", ["md"])[0].lower()
    eng = _engine(h)
    rep = eng.health_audit()
    if fmt == "sarif":
        h.send_json(render_sarif_report(rep, iac_topology=eng.iac_topology(), cve_report=eng.cve_report()))
        return
    md_bytes = render_markdown_report(rep, project_name=h.project_dir.name).encode("utf-8")
    h.send_response(200)
    h.send_cors_headers()
    h.send_header("Content-Type", "text/markdown; charset=utf-8")
    h.send_header("Content-Length", str(len(md_bytes)))
    h.end_headers()
    h.wfile.write(md_bytes)


def _api_mission_pack(h: PortalRequestHandler, query: dict) -> None:
    task = query.get("task", query.get("q", [""]))[0]
    max_tok = _qint(query, "max_tokens", 6000, 1, 20000)
    h.send_json(_engine(h).mission_pack(task=task, max_tokens=max_tok))


def _api_pr_context(h: PortalRequestHandler, query: dict) -> None:
    try:
        base = safe_git_ref(query.get("base", ["main"])[0], "main")
    except ValueError as exc:
        raise BadRequest(str(exc)) from None
    h.send_json(_engine(h).pr_context(base=base))


def _csv(query: dict, name: str) -> list[str]:
    return [x.strip() for x in query.get(name, [""])[0].split(",") if x.strip()]


def _api_test_oracle(h: PortalRequestHandler, query: dict) -> None:
    max_t = _qint(query, "max_tests", 8, 1, 50)
    inc_slow = query.get("include_slow", ["0"])[0] in _TRUE
    h.send_json(
        _engine(h).test_oracle(
            files=_csv(query, "files"), symbols=_csv(query, "symbols"), max_tests=max_t, include_slow=inc_slow
        )
    )


def _api_data_contracts(h: PortalRequestHandler, query: dict) -> None:
    kind_q = query.get("kind", [""])[0]
    q_str = query.get("query", [""])[0]
    detail = query.get("detail", ["full"])[0]
    eng = _engine(h)
    if kind_q:
        h.send_json(eng.contract(kind=kind_q, query=q_str, detail=detail))
    else:
        h.send_json(eng.data_contracts_full())


def _api_runtime_modes(h: PortalRequestHandler, query: dict) -> None:
    q_str = query.get("query", [""])[0]
    detail = query.get("detail", ["full"])[0]
    eng = _engine(h)
    if q_str or detail != "full":
        h.send_json(eng.contract(kind="runtime_modes", query=q_str, detail=detail))
    else:
        h.send_json(eng.runtime_modes_full())


def _api_file(h: PortalRequestHandler, query: dict) -> None:
    filepath = query.get("path", [""])[0]
    target = safe_resolve_text_file(h.project_dir, filepath)
    if target and target.exists() and target.is_file():
        try:
            if target.stat().st_size > MAX_FILE_BYTES:
                h.send_json({"ok": False, "error": f"File too large (max {MAX_FILE_BYTES} bytes)"}, status=413)
                return
            text = target.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            h._internal_error(exc)
            return
        h.send_json({"content": text, "path": filepath})
        return
    h.send_json({"ok": False, "error": "File not found"}, status=404)


_GET_ROUTES: dict[str, Callable[[PortalRequestHandler, dict], None]] = {
    **{p: _make_engine_route(m, ps) for p, (m, ps) in _ENGINE_GET.items()},
    "/api/stats": _api_stats,
    "/api/tree": _api_tree,
    "/api/live-events": _api_live_events,
    "/api/telemetry": _api_telemetry,
    "/api/rebuild/status": _api_rebuild_status,
    "/api/live-status": _api_live_status,
    "/api/meta/head": _api_meta_head,
    "/api/search": _api_search,
    "/api/arch-diff": _api_arch_diff,
    "/api/endpoints": _api_endpoints,
    "/api/backlinks": _api_backlinks,
    "/api/audit-report": _api_audit_report,
    "/api/mission-pack": _api_mission_pack,
    "/api/pr-context": _api_pr_context,
    "/api/test-oracle": _api_test_oracle,
    "/api/data-contracts": _api_data_contracts,
    "/api/runtime-modes": _api_runtime_modes,
    "/api/file": _api_file,
}


# ---------------------------------------------------------------------------
# POST routes (called after host/auth/content-type checks in do_POST).
# ---------------------------------------------------------------------------
def _post_rebuild(h: PortalRequestHandler) -> None:
    if not PortalRequestHandler._rebuild_lock.acquire(blocking=False):
        h.send_json({"status": "busy", "message": "Rebuild already in progress"}, status=409)
        return
    threading.Thread(target=h._run_background_rebuild, daemon=True).start()
    h.send_json({"status": "accepted", "message": "Background portal rebuild started"})


def _post_codemode(h: PortalRequestHandler) -> None:
    if os.environ.get("PORTAL_ENABLE_CODEMODE", "0") != "1":
        h.send_json(
            {"ok": False, "error": "Code Mode over HTTP is disabled (set PORTAL_ENABLE_CODEMODE=1 to enable)"},
            status=403,
        )
        return
    payload = h._read_json_body()
    if payload is None:
        return
    code_str = str(payload.get("code", ""))
    from knowledge_portal.codemode_sandbox import CodeModeLimitError, CodeModeSecurityError, execute_codemode

    eng = _engine(h)
    try:
        res = execute_codemode(eng, code_str)
    except (CodeModeSecurityError, CodeModeLimitError) as exc:
        # Sandbox policy messages are written by us and safe to show to the caller.
        h.send_json({"ok": False, "error": str(exc)}, status=400)
        return
    except Exception as exc:
        h._log_error(exc)
        h.send_json({"ok": False, "error": "Code execution failed"})
        return
    h.send_json({"ok": True, "result": res})


def _post_task_tool(h: PortalRequestHandler, kind: str) -> None:
    """Shared body parsing/validation for slice-for-task, check-diff and handoff-pack."""
    payload = h._read_json_body()
    if payload is None:
        return
    eng = _engine(h)
    max_default = 2000 if kind == "slice" else 1500
    max_tokens = _clamp_int(payload.get("max_tokens"), "max_tokens", max_default, 1, 20000)
    files = payload.get("files") or []
    focus = payload.get("focus_paths") or []
    for lst_name, lst in (("files", files), ("focus_paths", focus)):
        if not isinstance(lst, list) or len(lst) > 200 or not all(isinstance(x, str) for x in lst):
            raise BadRequest(f"'{lst_name}' must be a list of strings")
    if kind == "slice":
        res = eng.slice_for_task(task=str(payload.get("task", "")), max_tokens=max_tokens, focus_paths=focus)
    elif kind == "check-diff":
        base_raw = payload.get("base")
        try:
            base = safe_git_ref(base_raw if base_raw is not None else "HEAD", "HEAD")
        except ValueError as exc:
            raise BadRequest(str(exc)) from None
        if any(f.strip().startswith("-") for f in files):
            raise BadRequest("Invalid path")
        res = eng.check_diff(files=files, base=base, max_tokens=max_tokens)
    else:
        if any(f.strip().startswith("-") for f in files):
            raise BadRequest("Invalid path")
        res = eng.handoff_pack(task=str(payload.get("task", "")), files=files, max_tokens=max_tokens)
    h.send_json(res)


_POST_ROUTES: dict[str, Callable[[PortalRequestHandler], None]] = {
    "/api/rebuild": _post_rebuild,
    "/api/sync": _post_rebuild,
    "/api/codemode": _post_codemode,
    "/api/slice-for-task": lambda h: _post_task_tool(h, "slice"),
    "/api/check-diff": lambda h: _post_task_tool(h, "check-diff"),
    "/api/handoff-pack": lambda h: _post_task_tool(h, "handoff-pack"),
}


# ---------------------------------------------------------------------------
# Operations: health probes, read-auth, rate limiting, graceful shutdown.
# ---------------------------------------------------------------------------
_STATIC_UI_SUFFIXES = frozenset(
    {
        ".html",
        ".js",
        ".mjs",
        ".css",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".ico",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".svg",
        ".webp",
        ".wasm",
        ".map",
    }
)
_RATE_LIMITED_PATHS = frozenset(
    {
        "/api/rebuild",
        "/api/sync",
        "/api/codemode",
        "/api/slice-for-task",
        "/api/check-diff",
        "/api/handoff-pack",
        "/api/impact",
        "/api/context-pack",
        "/api/search",
        "/api/mission-pack",
    }
)
DEFAULT_RATE_LIMIT = "30/min"
_LIMITER_LOCK = threading.Lock()
_LIMITER_STATE: tuple[str, TokenBucketLimiter | None] | None = None
_READY_CACHE: dict[str, tuple[tuple[int, int], bool]] = {}


def _require_auth_mode() -> str:
    """'mutations' (default) or 'all'. Unknown values fail closed to 'all'."""
    mode = os.environ.get("PORTAL_REQUIRE_AUTH", "mutations").strip().lower() or "mutations"
    return "mutations" if mode == "mutations" else "all"


def _is_public_read(path: str) -> bool:
    """Paths reachable without a token even with PORTAL_REQUIRE_AUTH=all: probes and static UI files."""
    if path in _PROBE_ROUTES:
        return True
    if path.startswith("/api/") or path in ("/llms.txt", "/llms-full.txt"):
        return False
    if path in ("/", "/index.html"):
        return True
    parts = [p.lower() for p in urllib.parse.unquote(path).split("/") if p]
    if "data" in parts[:-1]:  # generated data reveals code structure
        return False
    return bool(parts) and Path(parts[-1]).suffix in _STATIC_UI_SUFFIXES


def _get_limiter() -> TokenBucketLimiter | None:
    global _LIMITER_STATE
    spec = os.environ.get("PORTAL_RATE_LIMIT", DEFAULT_RATE_LIMIT)
    with _LIMITER_LOCK:
        if _LIMITER_STATE is None or _LIMITER_STATE[0] != spec:
            _LIMITER_STATE = (spec, limiter_from_env(spec))
        return _LIMITER_STATE[1]


def _probe_healthz(h: PortalRequestHandler) -> None:
    from knowledge_portal import __version__

    h.send_json({"status": "ok", "version": __version__})


def _readiness_reasons(h: PortalRequestHandler) -> list[str]:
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
    if PortalRequestHandler._rebuild_state.get("phase") == "error":
        reasons.append("rebuild_failed")
    return reasons


def _probe_readyz(h: PortalRequestHandler) -> None:
    from knowledge_portal import __version__

    reasons = _readiness_reasons(h)
    body: dict[str, Any] = {"status": "ready" if not reasons else "not_ready", "version": __version__}
    body["rebuilding"] = bool(PortalRequestHandler._rebuild_state.get("rebuilding"))
    if reasons:
        body["reasons"] = reasons
    h.send_json(body, status=503 if reasons else 200)


_PROBE_ROUTES: dict[str, Callable[[PortalRequestHandler], None]] = {
    "/healthz": _probe_healthz,
    "/readyz": _probe_readyz,
}


class _PortalServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that counts in-flight requests so shutdown can drain them."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._inflight = 0
        self._inflight_cv = threading.Condition()

    def process_request_thread(self, request: Any, client_address: Any) -> None:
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
        print(f"\nReceived signal {signum}, shutting down gracefully...", flush=True)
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
    server.server_close()  # stop accepting; SSE loops already end via _SHUTDOWN
    drained = server.wait_idle(timeout) if hasattr(server, "wait_idle") else True
    deadline = time.monotonic() + timeout
    while PortalRequestHandler._rebuild_lock.locked() and time.monotonic() < deadline:
        time.sleep(0.1)  # let a running rebuild finish writing its data files
    try:
        from knowledge_portal.codemode_sandbox import shutdown_pool

        shutdown_pool()
    except Exception:  # noqa: BLE001 - best effort during exit
        pass
    if not drained:
        print("Shutdown timeout reached; abandoning in-flight requests.", flush=True)


def run_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    template_dir: str | os.PathLike[str] | None = None,
    project_dir: str | os.PathLike[str] | None = None,
    data_dir: str | os.PathLike[str] | None = None,
) -> None:
    """Serve the UI from ``template_dir`` (default: packaged UI) and generated data from the resolved data dir."""
    global _SERVER_START_TIME
    paths = resolve_paths(project_dir=project_dir, data_dir=data_dir, ui_dir=template_dir)
    PortalRequestHandler.template_dir = paths.ui_dir
    PortalRequestHandler.data_dir = paths.data_dir
    PortalRequestHandler.project_dir = paths.project_dir

    _SERVER_START_TIME = time.time()
    generated = resolve_startup_token(host, os.environ)
    if generated:
        os.environ["PORTAL_API_TOKEN"] = generated
    _sample_cpu_pct()
    if _require_auth_mode() == "all" and not os.environ.get("PORTAL_API_TOKEN"):
        generated = generated or secrets.token_urlsafe(32)
        os.environ["PORTAL_API_TOKEN"] = generated
    _SHUTDOWN.clear()
    server = _PortalServer((host, port), PortalRequestHandler)
    print(f"Knowledge Portal running on http://{host}:{port}/dashboard.html", flush=True)
    print(f"  UI: {paths.ui_dir}\n  Data: {paths.data_dir}", flush=True)
    if not (paths.data_dir / "graph.json").is_file():
        print(
            "  No data yet: run `knowledge-portal scan <project>` (the dashboard shows an empty state until then).",
            flush=True,
        )
    if generated:
        print(
            "API token required for mutating requests"
            + (" and all reads (PORTAL_REQUIRE_AUTH=all)" if _require_auth_mode() == "all" else "")
            + ".\n"
            f"  Token (shown once): {generated}\n"
            "  Send it as 'X-Portal-Token: <token>' or 'Authorization: Bearer <token>'. "
            "Set PORTAL_API_TOKEN to choose your own or PORTAL_READ_ONLY=1 to disable mutations.",
            flush=True,
        )
    if not _is_loopback_host(host) and _require_auth_mode() != "all":
        print(
            "WARNING: bound to a non-loopback address with read access open: anyone who can reach this port can "
            "read the generated code-structure data. Set PORTAL_REQUIRE_AUTH=all (and PORTAL_API_TOKEN) to require "
            "a token for every request except /healthz, /readyz and static UI files.",
            file=sys.stderr,
            flush=True,
        )
    restore = _install_signal_handlers(server)
    try:
        server.serve_forever()
    finally:
        restore()
        print("Stopping server...", flush=True)
        _graceful_stop(server, _shutdown_timeout())
