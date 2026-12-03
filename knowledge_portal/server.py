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
import sys
import threading
import time
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from knowledge_portal.core.gitsafe import safe_git_ref

mimetypes.add_type("application/wasm", ".wasm")

_DENY_PARTS = {".git", ".hg", ".svn", "__pycache__", "frozen"}
_DENY_SUFFIXES = (
    ".key", ".pem", ".p12", ".pfx", ".sqlite", ".db", ".crt", ".jks", ".keystore", ".kdbx", ".tfstate",
)
_DENY_BASENAMES = frozenset({"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"})
_TEXT_EXTENSIONS = frozenset({
    ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".vue", ".sql", ".yml", ".yaml", ".json", ".md", ".txt",
    ".toml", ".cfg", ".ini", ".html", ".css", ".go", ".rs", ".java", ".kt", ".rb", ".php", ".cs", ".sh",
    ".proto", ".graphql", ".tf",
})
_TEXT_BASENAMES = frozenset({"dockerfile", "makefile", "readme", "license"})
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_POST_BYTES = 64 * 1024
MAX_SSE_CLIENTS = 16
_SSE_SLOTS = threading.BoundedSemaphore(MAX_SSE_CLIENTS)
_SERVER_START_TIME = time.time()
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_WILDCARD_HOSTS = frozenset({"", "0.0.0.0", "::"})  # nosec B104

PORTAL_CSP = (
    "default-src 'self'; script-src 'self' blob: 'unsafe-inline' 'wasm-unsafe-eval'; "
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
    candidates = [
        Path(__file__).resolve().parent.parent / "template",
        Path.cwd() / "template",
        Path("/app/template"),
        Path(__file__).resolve().parent / "template",
    ]
    for c in candidates:
        if c.exists() and (c / "dashboard.html").exists():
            return c
    return candidates[0]


class PortalRequestHandler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".wasm": "application/wasm"}
    template_dir = get_template_dir()
    project_dir = Path.cwd()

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
        if expected:
            token = self.headers.get("X-Portal-Token", "")
            if not token:
                auth = self.headers.get("Authorization", "")
                if auth.startswith("Bearer "):
                    token = auth[7:].strip()
            if not token or not hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8")):
                return False, 401, "Unauthorized"
        return True, 200, "OK"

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
        "rebuilding": False, "phase": "idle", "processed": 0, "total": 4, "percent": 0, "message": "Idle",
    }

    def _run_background_rebuild(self) -> None:
        try:
            from knowledge_portal.orchestrator import run_portal_rebuild

            data_dir = self.template_dir / "data"
            PortalRequestHandler._rebuild_state.update({
                "rebuilding": True, "phase": "scan", "processed": 1, "percent": 25,
                "message": "Running 3-Wave parallel portal rebuild...",
            })
            summary = run_portal_rebuild(
                self.project_dir,
                data_dir,
                template_dir=self.template_dir,
                use_cache=True,
                parallel=True,
                emit_js=False,
            )
            PortalRequestHandler._rebuild_state.update({
                "rebuilding": False, "phase": "done", "processed": 4, "percent": 100,
                "message": f"Rebuild complete ({summary.get('elapsed_sec', 0)}s)",
            })
        except Exception as exc:
            self._log_error(exc)
            PortalRequestHandler._rebuild_state.update({"rebuilding": False, "phase": "error", "message": "Rebuild failed (see server log)"})
        finally:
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
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path in ("/api/rebuild", "/api/sync"):
            if not PortalRequestHandler._rebuild_lock.acquire(blocking=False):
                self.send_json({"status": "busy", "message": "Rebuild already in progress"}, status=409)
                return
            t = threading.Thread(target=self._run_background_rebuild, daemon=True)
            t.start()
            self.send_json({"status": "accepted", "message": "Background portal rebuild started"})
            return

        if path == "/api/codemode":
            if os.environ.get("PORTAL_ENABLE_CODEMODE", "0") != "1":
                self.send_json({"ok": False, "error": "Code Mode over HTTP is disabled (set PORTAL_ENABLE_CODEMODE=1 to enable)"}, status=403)
                return
            payload = self._read_json_body()
            if payload is None:
                return
            code_str = str(payload.get("code", ""))
            from knowledge_portal.codemode_sandbox import execute_codemode
            from knowledge_portal.mcp_server import PortalMcpEngine
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            from knowledge_portal.codemode_sandbox import CodeModeLimitError, CodeModeSecurityError
            try:
                res = execute_codemode(eng, code_str)
            except (CodeModeSecurityError, CodeModeLimitError) as exc:
                # Sandbox policy messages are written by us and safe to show to the caller.
                self.send_json({"ok": False, "error": str(exc)}, status=400)
                return
            except Exception as exc:
                self._log_error(exc)
                self.send_json({"ok": False, "error": "Code execution failed"})
                return
            self.send_json({"ok": True, "result": res})
            return

        if path in ("/api/slice-for-task", "/api/check-diff", "/api/handoff-pack"):
            payload = self._read_json_body()
            if payload is None:
                return
            from knowledge_portal.mcp_server import PortalMcpEngine
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            max_default = 2000 if path == "/api/slice-for-task" else 1500
            max_tokens = _clamp_int(payload.get("max_tokens"), "max_tokens", max_default, 1, 20000)
            files = payload.get("files") or []
            focus = payload.get("focus_paths") or []
            for lst_name, lst in (("files", files), ("focus_paths", focus)):
                if not isinstance(lst, list) or len(lst) > 200 or not all(isinstance(x, str) for x in lst):
                    raise BadRequest(f"'{lst_name}' must be a list of strings")
            if path == "/api/slice-for-task":
                res = eng.slice_for_task(task=str(payload.get("task", "")), max_tokens=max_tokens, focus_paths=focus)
            elif path == "/api/check-diff":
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
            self.send_json(res)
            return

        self.send_json({"ok": False, "error": "POST endpoint not found"}, status=404)

    def do_GET(self) -> None:
        if self._reject_bad_host():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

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
            candidate = self.template_dir / fname
            if not candidate.is_file():
                self.send_json({"ok": False, "error": f"{fname} has not been generated (run a scan or rebuild first)"}, status=404)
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

        target = safe_resolve_under(self.template_dir, path, url_encoded=True)
        if target and target.exists() and target.is_file():
            self.serve_file(target)
            return

        if target and target.suffix.lower() == ".js":
            tpl_resolved = self.template_dir.resolve()
            if target.parent in (tpl_resolved / "data", tpl_resolved / "views" / "data"):
                stub = b"/* optional offline wrapper omitted in HTTP mode */\n"
                self.send_response(200)
                self.send_cors_headers()
                self.send_header("Content-Type", "application/javascript; charset=utf-8")
                self.send_header("Content-Length", str(len(stub)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(stub)
                return

        self.send_error(404, "File not found")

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
        if path == "/api/stats":
            data_file = self.template_dir / "data" / "graph.json"
            empty_stats: dict[str, object] = {
                "total_files": 0, "total_words": 0, "total_nodes": 0, "total_edges": 0,
                "communities": 0, "orphan_count": 0, "top_connected": [],
            }
            if data_file.exists():
                try:
                    self.send_json(_compute_graph_stats(json.loads(data_file.read_text(encoding="utf-8"))))
                    return
                except (OSError, ValueError, AttributeError, TypeError):
                    pass
            self.send_json(empty_stats)

        elif path == "/api/tree":
            scope = query.get("scope", ["docs"])[0]
            allowed_exts = {".py", ".ts", ".tsx", ".js", ".jsx", ".vue", ".sql", ".yml", ".yaml", ".json", ".md"} if scope == "code" else {".md"}
            tree = []
            for item in sorted(self.project_dir.iterdir(), key=lambda x: x.name):
                if item.name.startswith(".") or item.name in ("venv", "__pycache__", "node_modules", "dist", "build", "frozen"):
                    continue
                if item.is_dir():
                    children = []
                    for child in sorted(item.rglob("*")):
                        if not child.is_file() or child.suffix.lower() not in allowed_exts:
                            continue
                        if any(p in _DENY_PARTS or p.startswith(".") for p in child.parts):
                            continue
                        children.append({
                            "name": str(child.relative_to(item)).replace("\\", "/") if scope == "code" else child.name,
                            "type": "file",
                            "path": str(child.relative_to(self.project_dir)).replace("\\", "/"),
                        })
                        if len(children) >= 300:
                            break
                    if children:
                        tree.append({"name": item.name, "type": "directory", "children": children})
            self.send_json(tree)

        elif path == "/api/live-events":
            if not _SSE_SLOTS.acquire(blocking=False):
                self.send_json({"ok": False, "error": "Too many live-event connections"}, status=503)
                return
            try:
                self.send_response(200)
                self.send_cors_headers()
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                try:
                    self.wfile.write(b'data: {"status": "connected"}\n\n')
                    self.wfile.flush()
                    for _ in range(30):
                        time.sleep(2.0)
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                except Exception:
                    pass
            finally:
                _SSE_SLOTS.release()

        elif path == "/api/telemetry":
            disk_pct, disk_free_gb = 0.0, 0.0
            try:
                du = shutil.disk_usage(str(self.project_dir))
                if du.total > 0:
                    disk_pct = round(100.0 * du.used / du.total, 1)
                    disk_free_gb = round(du.free / (1024 ** 3), 1)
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
            self.send_json({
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
            })

        elif path == "/api/rebuild/status":
            self.send_json(PortalRequestHandler._rebuild_state)

        elif path in ("/api/live-status", "/api/meta/head"):
            from datetime import datetime, timezone
            from knowledge_portal.core.freshness import get_git_branch, get_git_head_sha

            git_sha = get_git_head_sha(self.project_dir, use_cache=True, ttl_sec=10.0)
            git_branch = get_git_branch(self.project_dir, use_cache=True, ttl_sec=10.0)
            server_time = datetime.now(timezone.utc).isoformat()
            if path == "/api/meta/head":
                self.send_json({
                    "git_head_sha": git_sha,
                    "git_branch": git_branch,
                    "server_time": server_time,
                })
                return
            data_dir = self.template_dir / "data"
            domains: dict[str, float] = {}
            if data_dir.is_dir():
                for jf in sorted(data_dir.glob("*.json")):
                    try:
                        domains[jf.stem] = round(jf.stat().st_mtime, 3)
                    except OSError:
                        pass
            last_sync = max(domains.values()) if domains else 0.0
            self.send_json({
                "active": False,
                "git_head_sha": git_sha,
                "git_branch": git_branch,
                "server_time": server_time,
                "last_sync": last_sync,
                "domains": domains,
            })

        elif path == "/api/search":
            from knowledge_portal.indexer.fts_engine import FtsSearchEngine
            q = query.get("q", [""])[0]
            expand = query.get("expand", ["0"])[0] in ("1", "true", "yes")
            lim = _qint(query, "limit", 30, 1, 50)
            engine = FtsSearchEngine(self.template_dir / "data")
            self.send_json(engine.search(q, limit=lim, expand_graph=expand))

        elif path == "/api/context-pack":
            from knowledge_portal.mcp_server import PortalMcpEngine
            q = query.get("q", [""])[0]
            max_tok = _qint(query, "max_tokens", 4000, 1, 20000)
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.context_pack(q, max_tokens=max_tok))

        elif path == "/api/impact":
            from knowledge_portal.mcp_server import PortalMcpEngine
            target = query.get("target", [""])[0]
            depth = _qint(query, "depth", 3, 1, 5)
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.impact(target, max_depth=depth))

        elif path == "/api/health-audit":
            from knowledge_portal.mcp_server import PortalMcpEngine
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.health_audit())

        elif path == "/api/arch-diff":
            from knowledge_portal.generators.arch_health import generate_arch_diff
            diff_file = self.template_dir / "data" / "arch-diff.json"
            if diff_file.exists():
                self.send_json(json.loads(diff_file.read_text(encoding="utf-8")))
            else:
                self.send_json(generate_arch_diff(self.template_dir / "data"))

        elif path == "/api/endpoints":
            from knowledge_portal.generators.api_catalog import generate_api_catalog
            ep_file = self.template_dir / "data" / "api-catalog.json"
            if ep_file.exists():
                self.send_json(json.loads(ep_file.read_text(encoding="utf-8")))
            else:
                self.send_json(generate_api_catalog(self.project_dir, self.template_dir / "data"))

        elif path == "/api/backlinks":
            target_p = query.get("path", [""])[0].replace("\\", "/").lower()
            backlinks: list[dict[str, str]] = []
            graph_file = self.template_dir / "data" / "graph.json"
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
            self.send_json({"path": target_p, "count": len(backlinks), "backlinks": backlinks[:50]})

        elif path == "/api/audit-report":
            from knowledge_portal.generators.audit_report import render_markdown_report, render_sarif_report
            from knowledge_portal.mcp_server import PortalMcpEngine
            fmt = query.get("format", ["md"])[0].lower()
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            rep = eng.health_audit()
            if fmt == "sarif":
                self.send_json(render_sarif_report(rep, iac_topology=eng.iac_topology(), cve_report=eng.cve_report()))
            else:
                md_bytes = render_markdown_report(rep, project_name=self.project_dir.name).encode("utf-8")
                self.send_response(200)
                self.send_cors_headers()
                self.send_header("Content-Type", "text/markdown; charset=utf-8")
                self.send_header("Content-Length", str(len(md_bytes)))
                self.end_headers()
                self.wfile.write(md_bytes)

        elif path == "/api/call-graph":
            from knowledge_portal.mcp_server import PortalMcpEngine
            sym = query.get("symbol", [""])[0]
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.call_graph(symbol=sym))

        elif path == "/api/ownership":
            from knowledge_portal.mcp_server import PortalMcpEngine
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.ownership())

        elif path == "/api/invariants":
            from knowledge_portal.mcp_server import PortalMcpEngine
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.invariants())

        elif path == "/api/mission-pack":
            from knowledge_portal.mcp_server import PortalMcpEngine
            task = query.get("task", query.get("q", [""]))[0]
            max_tok = _qint(query, "max_tokens", 6000, 1, 20000)
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.mission_pack(task=task, max_tokens=max_tok))

        elif path == "/api/pr-context":
            from knowledge_portal.mcp_server import PortalMcpEngine
            try:
                base = safe_git_ref(query.get("base", ["main"])[0], "main")
            except ValueError as exc:
                raise BadRequest(str(exc)) from None
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.pr_context(base=base))

        elif path == "/api/config-matrix":
            from knowledge_portal.mcp_server import PortalMcpEngine
            drift = query.get("drift_only", ["0"])[0] in ("1", "true")
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.config_matrix(drift_only=drift))

        elif path == "/api/iac-topology":
            from knowledge_portal.mcp_server import PortalMcpEngine
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.iac_topology())

        elif path == "/api/ai-registry":
            from knowledge_portal.mcp_server import PortalMcpEngine
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.ai_registry())

        elif path == "/api/compliance":
            from knowledge_portal.mcp_server import PortalMcpEngine
            fw = query.get("framework", ["all"])[0]
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.compliance_posture(framework=fw))

        elif path == "/api/cve-report":
            from knowledge_portal.mcp_server import PortalMcpEngine
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.cve_report())

        elif path == "/api/dead-code":
            from knowledge_portal.mcp_server import PortalMcpEngine
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.dead_code())

        elif path == "/api/quality-telemetry":
            from knowledge_portal.mcp_server import PortalMcpEngine
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.quality_telemetry())

        elif path == "/api/git-dag":
            from knowledge_portal.mcp_server import PortalMcpEngine
            refresh = query.get("refresh", ["0"])[0] in ("1", "true", "yes")
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.git_dag(refresh=refresh))

        elif path == "/api/adr-graph":
            from knowledge_portal.mcp_server import PortalMcpEngine
            domain = query.get("domain", [""])[0]
            status = query.get("status", [""])[0]
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.adr_graph(domain=domain, status=status))

        elif path == "/api/mission-control":
            from knowledge_portal.mcp_server import PortalMcpEngine
            refresh = query.get("refresh", ["0"])[0] in ("1", "true", "yes")
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.mission_control(refresh=refresh))

        elif path == "/api/module-cards":
            from knowledge_portal.mcp_server import PortalMcpEngine
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.module_cards())

        elif path == "/api/test-oracle":
            from knowledge_portal.mcp_server import PortalMcpEngine
            files_q = [x.strip() for x in query.get("files", [""])[0].split(",") if x.strip()]
            syms_q = [x.strip() for x in query.get("symbols", [""])[0].split(",") if x.strip()]
            max_t = _qint(query, "max_tests", 8, 1, 50)
            inc_slow = query.get("include_slow", ["0"])[0] in ("1", "true", "yes")
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.test_oracle(files=files_q, symbols=syms_q, max_tests=max_t, include_slow=inc_slow))

        elif path == "/api/agent-instructions-audit":
            from knowledge_portal.mcp_server import PortalMcpEngine
            detail = query.get("detail", ["full"])[0]
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.agent_instructions_audit(detail=detail))

        elif path == "/api/sarif-findings":
            from knowledge_portal.mcp_server import PortalMcpEngine
            tool_q = query.get("tool", [""])[0]
            sev_q = query.get("severity", [""])[0]
            detail = query.get("detail", ["full"])[0]
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.sarif_findings(tool=tool_q, severity=sev_q, detail=detail))

        elif path == "/api/vertical-slices":
            from knowledge_portal.mcp_server import PortalMcpEngine
            q_str = query.get("query", [""])[0]
            layer_q = query.get("layer", ["all"])[0]
            detail = query.get("detail", ["full"])[0]
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.vertical_slice(query=q_str, layer=layer_q, detail=detail))

        elif path == "/api/async-topology":
            from knowledge_portal.mcp_server import PortalMcpEngine
            kind_q = query.get("kind", ["all"])[0]
            q_str = query.get("query", [""])[0]
            detail = query.get("detail", ["full"])[0]
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            self.send_json(eng.async_topology(kind=kind_q, query=q_str, detail=detail))

        elif path == "/api/data-contracts":
            from knowledge_portal.mcp_server import PortalMcpEngine
            kind_q = query.get("kind", [""])[0]
            q_str = query.get("query", [""])[0]
            detail = query.get("detail", ["full"])[0]
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            if kind_q:
                self.send_json(eng.contract(kind=kind_q, query=q_str, detail=detail))
            else:
                self.send_json(eng.data_contracts_full())

        elif path == "/api/runtime-modes":
            from knowledge_portal.mcp_server import PortalMcpEngine
            q_str = query.get("query", [""])[0]
            detail = query.get("detail", ["full"])[0]
            eng = PortalMcpEngine(self.project_dir, self.template_dir / "data")
            if q_str or detail != "full":
                self.send_json(eng.contract(kind="runtime_modes", query=q_str, detail=detail))
            else:
                self.send_json(eng.runtime_modes_full())

        elif path == "/api/file":
            filepath = query.get("path", [""])[0]
            target = safe_resolve_text_file(self.project_dir, filepath)
            if target and target.exists() and target.is_file():
                try:
                    if target.stat().st_size > MAX_FILE_BYTES:
                        self.send_json({"ok": False, "error": f"File too large (max {MAX_FILE_BYTES} bytes)"}, status=413)
                        return
                    text = target.read_text(encoding="utf-8", errors="replace")
                except OSError as exc:
                    self._internal_error(exc)
                    return
                self.send_json({"content": text, "path": filepath})
                return
            self.send_json({"ok": False, "error": "File not found"}, status=404)

        else:
            self.send_json({"ok": False, "error": "API endpoint not found"}, status=404)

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
        top.append({"id": nid, "name": n.get("label") or n.get("name") or nid, "label": n.get("label") or n.get("name") or nid, "path": n.get("path"), "degree": deg})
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


def run_server(host: str = "127.0.0.1", port: int = 8000, template_dir: str | None = None, project_dir: str | None = None) -> None:
    global _SERVER_START_TIME
    PortalRequestHandler.template_dir = Path(template_dir) if template_dir else get_template_dir()
    if project_dir:
        PortalRequestHandler.project_dir = Path(project_dir)

    _SERVER_START_TIME = time.time()
    generated = resolve_startup_token(host, os.environ)
    if generated:
        os.environ["PORTAL_API_TOKEN"] = generated
    _sample_cpu_pct()
    server = ThreadingHTTPServer((host, port), PortalRequestHandler)
    print(f"Knowledge Portal running on http://{host}:{port}/dashboard.html", flush=True)
    if generated:
        print(
            "Binding to a non-loopback address: mutating requests require an API token.\n"
            f"  Token (shown once): {generated}\n"
            "  Send it as 'X-Portal-Token: <token>' or 'Authorization: Bearer <token>'. "
            "Set PORTAL_API_TOKEN to choose your own or PORTAL_READ_ONLY=1 to disable mutations.",
            flush=True,
        )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server...")
        server.server_close()
