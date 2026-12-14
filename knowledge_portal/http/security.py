"""Security primitives: Host allowlist, CORS/CSP headers, token auth and filesystem path safety."""

from __future__ import annotations

import hmac
import ipaddress
import os
import secrets
import urllib.parse
from email.message import Message
from pathlib import Path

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

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

_WILDCARD_HOSTS = frozenset({"", "0.0.0.0", "::"})  # noqa: S104  # nosec B104

PORTAL_CSP = (
    "default-src 'self'; script-src 'self' blob: 'wasm-unsafe-eval'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; "
    "connect-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'self'; "
    "frame-ancestors 'self'; form-action 'self'"
)


def _is_loopback_host(host: str) -> bool:
    """True when ``host`` is localhost or a loopback IP address."""
    h = host.strip("[]").lower()
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def resolve_startup_token(host: str, environ: os._Environ[str] | dict[str, str]) -> str | None:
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
    """Comma-separated environment variable as a list of trimmed, non-empty items."""
    return [x.strip() for x in os.environ.get(name, "").split(",") if x.strip()]


def _part_violations(parts: list[str]) -> bool:
    """True when any path component is empty, dotted, a traversal or a denied directory."""
    return any(
        part in ("..", "")
        or part.startswith(".")
        or part.lower() in _DENY_PARTS  # case-insensitive file systems (Windows, macOS)
        # Windows resolves "name." / "name " to "name" and "name:stream" to an alternate data stream or drive path,
        # which would sidestep the deny lists; no legitimate served file needs these shapes on any platform.
        or part.endswith((".", " "))
        or ":" in part
        for part in parts
    )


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
PROBE_PATHS = frozenset({"/healthz", "/readyz"})


def _require_auth_mode() -> str:
    """'mutations' (default) or 'all'. Unknown values fail closed to 'all'."""
    mode = os.environ.get("PORTAL_REQUIRE_AUTH", "mutations").strip().lower() or "mutations"
    return "mutations" if mode == "mutations" else "all"


def _is_public_read(path: str) -> bool:
    """Paths reachable without a token even with PORTAL_REQUIRE_AUTH=all: probes and static UI files."""
    if path in PROBE_PATHS:
        return True
    if path.startswith("/api/") or path in ("/llms.txt", "/llms-full.txt"):
        return False
    if path in ("/", "/index.html"):
        return True
    parts = [p.lower() for p in urllib.parse.unquote(path).split("/") if p]
    if "data" in parts[:-1]:  # generated data reveals code structure
        return False
    return bool(parts) and Path(parts[-1]).suffix in _STATIC_UI_SUFFIXES


def token_matches(headers: Message[str, str] | None, expected: str) -> bool:
    """Constant-time check of the X-Portal-Token / Bearer token in ``headers`` against ``expected``."""
    if headers is None:
        return False
    token = headers.get("X-Portal-Token", "")
    if not token:
        auth = headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:].strip()
    return bool(token) and hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8"))


def mutation_authorization(headers: Message[str, str] | None) -> tuple[bool, int, str]:
    """Decide whether a mutating request may proceed: (allowed, http_status, message)."""
    if os.environ.get("PORTAL_READ_ONLY", "0") == "1":
        return False, 403, "Portal is running in read-only mode"
    expected = os.environ.get("PORTAL_API_TOKEN", "")
    if expected and not token_matches(headers, expected):
        return False, 401, "Unauthorized"
    return True, 200, "OK"


def allowed_hosts(bound_address: object) -> set[str] | None:
    """Return the Host allowlist for a server bound to ``bound_address``, or None when disabled ('*')."""
    extra = {h.lower() for h in _split_env_list("PORTAL_ALLOWED_HOSTS")}
    if "*" in extra:
        return None
    allowed = set(_LOOPBACK_HOSTS) | extra
    bound = str(bound_address)
    if bound not in _WILDCARD_HOSTS:
        allowed.add(bound.lower())
    return allowed


def cors_headers(origin: str) -> list[tuple[str, str]]:
    """CORS response headers: none unless PORTAL_CORS_ORIGINS lists origins; echoes only a configured value."""
    allowed = _split_env_list("PORTAL_CORS_ORIGINS")
    if not allowed:
        return []
    out = [("Vary", "Origin")]
    match = next((o for o in allowed if o == origin), None) if origin else None
    if match:
        out.append(("Access-Control-Allow-Origin", match))
        out.append(("Access-Control-Allow-Methods", "GET, POST, OPTIONS"))
        out.append(("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Portal-Token"))
    return out


def security_headers() -> list[tuple[str, str]]:
    """Fixed hardening headers plus the Content-Security-Policy (override or disable via PORTAL_CSP)."""
    out = [
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "SAMEORIGIN"),
        ("Referrer-Policy", "no-referrer"),
        ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
    ]
    csp = os.environ.get("PORTAL_CSP", PORTAL_CSP)
    if csp:
        out.append(("Content-Security-Policy", csp))
    return out
