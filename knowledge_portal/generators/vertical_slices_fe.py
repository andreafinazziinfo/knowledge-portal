"""Frontend call/store extraction for vertical slices (regex tables and per-file extractors)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    "dist",
    "dev-dist",
    "build",
    "coverage",
    "vendor",
    "graphify-out",
    "knowledge_portal",
    ".next",
    ".nuxt",
    "out",
    "htmlcov",
}


FE_EXTENSIONS = {".vue", ".ts", ".tsx", ".js", ".jsx"}


COMPONENT_EXTENSIONS = {".vue", ".tsx", ".jsx"}


# Patterns for store definitions (Pinia, Redux Toolkit, Zustand)
_DEFINE_STORE_RE = re.compile(
    r"""(?:export\s+const\s+(?P<export>\w+)\s*=\s*)?defineStore\s*\(\s*['"](?P<id>[^'"]+)['"]""",
    re.MULTILINE,
)


_REDUX_SLICE_RE = re.compile(
    r"""(?:export\s+const\s+(?P<export>\w+)\s*=\s*)?createSlice\s*\(\s*\{\s*name\s*:\s*['"](?P<id>[^'"]+)['"]""",
    re.MULTILINE,
)


_ZUSTAND_STORE_RE = re.compile(
    r"""export\s+const\s+(?P<export>use\w+Store)\s*=\s*create\s*(?:<[^>]+>)?\s*\(""",
    re.MULTILINE,
)


# Local API prefix helper: const api = (p: string) => `${baseUrl}/api/v1/dataops${p}`
_API_HELPER_RE = re.compile(
    r"""const\s+(?P<fn>\w+)\s*=\s*\([^)]*\)\s*=>\s*`[^`]*?(?P<prefix>/api(?:/v\d+)?/[a-zA-Z0-9_\-/]+)\$\{[^}]+\}""",
)


# Direct URL literals in TS/JS/Vue
_API_URL_LITERAL_RE = re.compile(
    r"""(?P<quote>['"`])(?P<url>(?:https?://[^'"`\s]+|\$\{[^}]+\})?/api(?:/v\d+)?/[^'"`\s?#]+(?:\?[^'"`\s]*)?)(?P=quote)"""
)


_WS_URL_LITERAL_RE = re.compile(
    r"""(?P<quote>['"`])(?P<url>(?:wss?://[^'"`\s]+|\$\{[^}]+\})?(?:/api(?:/v\d+)?)?/ws/[^'"`\s?#]+)(?P=quote)"""
)


_AXIOS_CALL_RE = re.compile(
    r"""\b(?:axios|api|apiClient|http|client)\.(?P<method>get|post|put|patch|delete)\s*(?:<[^>]+>)?\s*\(\s*(?P<quote>['"`])(?P<url>[^'"`\s]+)(?P=quote)""",
    re.IGNORECASE,
)


_METHOD_OPT_RE = re.compile(r"""method\s*:\s*['"](GET|POST|PUT|PATCH|DELETE)['"]""", re.IGNORECASE)


_IMPORT_RE = re.compile(r"""import\s+(?P<spec>[\s\S]{1,300}?)\s+from\s+['"](?P<mod>[^'"]+)['"]""")


def normalize_api_path(raw: str) -> str:
    """Normalize dynamic frontend/backend URLs into a canonical `{param}` template."""
    s = raw.strip()
    s = re.sub(r"""^(?:https?|wss?)://[^/]+""", "", s)
    s = re.sub(r"""^\$\{[^}]+\}""", "", s)
    s = s.split("?", 1)[0].split("#", 1)[0]
    s = re.sub(r"""\$\{[^}]+\}""", "{param}", s)
    s = re.sub(r"""\{[^}]+\}""", "{param}", s)
    s = re.sub(r"""/:[a-zA-Z_][a-zA-Z0-9_]*""", "/{param}", s)
    s = re.sub(r"""<[^>]+>""", "{param}", s)
    s = re.sub(r"""/{2,}""", "/", s)
    if not s.startswith("/"):
        s = "/" + s
    if len(s) > 1 and s.endswith("/"):
        s = s[:-1]
    return s


def strip_api_prefix(norm_path: str) -> str:
    """Strip common `/api/v1` or `/api` prefixes so mounted routers match cleanly."""
    stripped = re.sub(r"""^/api(?:/v\d+)?(?=/|$)""", "", norm_path)
    return stripped if stripped else "/"


def _should_skip_file(rel: str) -> bool:
    """True for files that never get indexed (tests, declarations, minified bundles)."""
    low = rel.lower()
    if any(
        low.endswith(suf)
        for suf in (
            ".d.ts",
            ".generated.ts",
            ".min.js",
            ".spec.ts",
            ".spec.js",
            ".test.ts",
            ".test.js",
            ".test.tsx",
            ".spec.tsx",
        )
    ):
        return True
    parts = set(Path(rel).parts)
    return bool(parts & SKIP_DIRS)


def _walk_files(project_dir: Path, extensions: set[str]) -> list[Path]:
    """Frontend/backend files with the given extensions, skipping ignored directories."""
    results: list[Path] = []
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for fname in files:
            p = Path(root) / fname
            if p.suffix.lower() not in extensions:
                continue
            rel = p.relative_to(project_dir).as_posix()
            if _should_skip_file(rel):
                continue
            results.append(p)
    return sorted(results)


def _extract_fe_calls(content: str, rel_path: str) -> list[dict[str, Any]]:
    """Extract normalized HTTP/WS calls from a single frontend file."""
    calls: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int]] = set()

    # 1. Detect helper functions like `const api = (p: string) => `${base}/api/v1/dataops${p}``
    helper_prefixes: dict[str, str] = {}
    for m in _API_HELPER_RE.finditer(content):
        helper_prefixes[m.group("fn")] = m.group("prefix").rstrip("/")

    for fn_name, prefix in helper_prefixes.items():
        call_re = re.compile(rf"""\b{re.escape(fn_name)}\s*\(\s*(?P<q>['"`])(?P<subpath>/[^'"`]*)(?P=q)""")
        for m in call_re.finditer(content):
            line = content.count("\n", 0, m.start()) + 1
            raw_url = prefix + m.group("subpath")
            norm = normalize_api_path(raw_url)
            window = content[max(0, m.start() - 40) : min(len(content), m.end() + 180)]
            mm = _METHOD_OPT_RE.search(window)
            method = mm.group(1).upper() if mm else "ANY"
            key = (method, norm, line)
            if key not in seen:
                seen.add(key)
                calls.append(
                    {
                        "file": rel_path,
                        "line": line,
                        "method": method,
                        "raw_url": raw_url,
                        "norm_path": norm,
                        "kind": "http",
                    }
                )

    # 2. Explicit axios/api.get/post/put/patch/delete calls
    for m in _AXIOS_CALL_RE.finditer(content):
        raw_url = m.group("url")
        if not raw_url.startswith("/") and "/api" not in raw_url:
            continue
        line = content.count("\n", 0, m.start()) + 1
        norm = normalize_api_path(raw_url)
        method = m.group("method").upper()
        key = (method, norm, line)
        if key not in seen:
            seen.add(key)
            calls.append(
                {
                    "file": rel_path,
                    "line": line,
                    "method": method,
                    "raw_url": raw_url,
                    "norm_path": norm,
                    "kind": "http",
                }
            )

    # 3. Any string/template literal containing `/api/...`
    for m in _API_URL_LITERAL_RE.finditer(content):
        raw_url = m.group("url")
        tail = content[m.end() : m.end() + 30]
        if re.match(r"""^\s*\+\s*[a-zA-Z_]""", tail):
            raw_url = raw_url.rstrip("/") + "/{param}"
        line = content.count("\n", 0, m.start()) + 1
        norm = normalize_api_path(raw_url)
        line_start = content.rfind("\n", 0, m.start()) + 1
        line_prefix = content[line_start : m.start()].lstrip()
        if line_prefix.startswith("//") or line_prefix.startswith("*"):
            continue
        window = content[max(0, m.start() - 60) : min(len(content), m.end() + 200)]
        mm = _METHOD_OPT_RE.search(window)
        method = mm.group(1).upper() if mm else "ANY"
        key = (method, norm, line)
        if key not in seen:
            seen.add(key)
            calls.append(
                {
                    "file": rel_path,
                    "line": line,
                    "method": method,
                    "raw_url": raw_url,
                    "norm_path": norm,
                    "kind": "http",
                }
            )

    # 4. WebSocket literals
    for m in _WS_URL_LITERAL_RE.finditer(content):
        raw_url = m.group("url")
        line = content.count("\n", 0, m.start()) + 1
        norm = normalize_api_path(raw_url)
        key = ("WS", norm, line)
        if key not in seen:
            seen.add(key)
            calls.append(
                {
                    "file": rel_path,
                    "line": line,
                    "method": "WS",
                    "raw_url": raw_url,
                    "norm_path": norm,
                    "kind": "ws",
                }
            )

    return calls


def _extract_store_info(content: str, rel_path: str, calls: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Detect Pinia, Redux Toolkit, or Zustand store definitions and compute hygiene metrics."""
    store_id = ""
    export_name = ""
    framework = ""

    m = _DEFINE_STORE_RE.search(content)
    if m:
        store_id = m.group("id")
        export_name = m.group("export") or Path(rel_path).stem
        framework = "pinia"
    else:
        m = _REDUX_SLICE_RE.search(content)
        if m:
            store_id = m.group("id")
            export_name = m.group("export") or Path(rel_path).stem
            framework = "redux"
        else:
            m = _ZUSTAND_STORE_RE.search(content)
            if m:
                export_name = m.group("export")
                store_id = export_name
                framework = "zustand"

    if not store_id:
        return None

    loc = content.count("\n") + 1
    state_refs = len(re.findall(r"""\b(?:ref|shallowRef|reactive|computed)\s*(?:<[^>]+>)?\s*\(""", content))
    actions = len(
        re.findall(
            r"""\b(?:async\s+)?function\s+\w+\s*\(|\bconst\s+\w+\s*=\s*(?:async\s*)?\([^)]*\)\s*=>""",
            content,
        )
    )
    cross_store_deps: list[str] = []
    for im in _IMPORT_RE.finditer(content):
        mod = im.group("mod")
        if "/stores/" in mod or (mod.startswith("./") and "store" in mod.lower()):
            cross_store_deps.append(Path(mod).stem)

    is_god_store = loc >= 300 or state_refs >= 15 or actions >= 15
    return {
        "id": store_id,
        "name": export_name,
        "framework": framework,
        "file": rel_path,
        "loc": loc,
        "state_refs": state_refs,
        "actions": actions,
        "cross_store_deps": sorted(set(cross_store_deps)),
        "api_calls_count": len(calls),
        "endpoints": sorted({c["norm_path"] for c in calls}),
        "consumers": [],
        "is_god_store": is_god_store,
    }
