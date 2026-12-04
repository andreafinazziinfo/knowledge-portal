"""AI slop / cheat guard over a git diff (hallucinated imports, sync IO in async, test cheating)."""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

from knowledge_portal.core.gitsafe import safe_git_paths, safe_git_ref
from knowledge_portal.core.log import get_logger
from knowledge_portal.mcp_tools.gitrun import run_git

logger = get_logger(__name__)

_SYNC_IO_FUNCS = frozenset({"sleep", "urlopen", "get", "post", "put", "delete", "run", "call", "check_output"})
_SYNC_IO_MODS = frozenset({"time", "requests", "urllib", "subprocess"})

_STDLIB_MODULES: frozenset[str] = getattr(
    sys,
    "stdlib_module_names",
    frozenset(
        {
            "os",
            "sys",
            "re",
            "json",
            "math",
            "time",
            "pathlib",
            "typing",
            "ast",
            "collections",
            "itertools",
            "functools",
            "subprocess",
            "threading",
            "http",
            "urllib",
            "sqlite3",
            "argparse",
            "shutil",
            "hmac",
            "hashlib",
            "datetime",
            "logging",
            "dataclasses",
            "enum",
            "io",
            "csv",
            "xml",
            "asyncio",
            "contextlib",
            "copy",
            "tempfile",
            "unittest",
            "uuid",
            "fcntl",
        }
    ),
)


def _load_known_packages(data_dir: Path) -> set[str]:
    """Collect normalised package names from the stack inventory artifacts."""
    pkgs: set[str] = set()
    for fname in ("stack-ecosystem.json", "stack-inventory.json"):
        f = data_dir / fname
        if not f.is_file():
            continue
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
            items = raw.get("items") or raw.get("dependencies") or raw.get("packages") or []
            for item in items:
                if isinstance(item, dict) and item.get("name"):
                    n = str(item["name"]).lower().replace("-", "_")
                    pkgs.add(n)
                    pkgs.add(n.split("[", 1)[0])
        except (OSError, ValueError, AttributeError, TypeError):
            logger.warning("cannot read stack inventory %s", f, exc_info=True)
    return pkgs


#: Common pip distribution -> import alias mapping (QA-5): imports of these modules are never reported as phantom.
_PIP_IMPORT_ALIASES: dict[str, tuple[str, ...]] = {
    "jose": ("python_jose", "jose"),
    "yaml": ("pyyaml", "yaml"),
    "dotenv": ("python_dotenv", "dotenv"),
    "cv2": ("opencv_python", "opencv_python_headless", "cv2"),
    "pil": ("pillow", "pil"),
    "bs4": ("beautifulsoup4", "bs4"),
    "sklearn": ("scikit_learn", "sklearn"),
    "dateutil": ("python_dateutil", "dateutil"),
    "jwt": ("pyjwt", "python_jose", "jwt"),
    "psycopg2": ("psycopg2_binary", "psycopg2"),
    "psycopg": ("psycopg_binary", "psycopg"),
    "multipart": ("python_multipart", "multipart"),
    "git": ("gitpython", "git"),
    "websocket": ("websocket_client", "websocket"),
    "attr": ("attrs", "attr"),
    "google": ("google_genai", "google_generativeai", "google_auth", "protobuf"),
    "nautilus_trader": ("nautilus_trader",),
    "pydantic_settings": ("pydantic_settings",),
    "starlette": ("starlette", "fastapi"),
}

_LOCAL_TOP_DEFAULTS = frozenset({"app", "backend", "frontend", "scripts", "tests", "knowledge_portal", "src"})


def _phantom_import_alert(
    node: ast.Import | ast.ImportFrom, norm: str, local_tops: set[str], known_pkgs: set[str]
) -> dict[str, Any] | None:
    """Return a PHANTOM_IMPORT alert for the first unknown top-level module imported by ``node``."""
    if isinstance(node, ast.Import):
        mods = [a.name.split(".")[0] for a in node.names]
    else:
        mods = [] if node.level > 0 or not node.module else [node.module.split(".")[0]]
    for mod in mods:
        m_low = mod.lower()
        if m_low in _STDLIB_MODULES or m_low in local_tops or m_low in known_pkgs or m_low in _PIP_IMPORT_ALIASES:
            continue
        return {
            "rule": "PHANTOM_IMPORT",
            "severity": "WARN",
            "path": norm,
            "detail": f"Import `{mod}` not found in stdlib, local packages, or stack inventory.",
        }
    return None


def _sync_io_alert(node: ast.AsyncFunctionDef, norm: str) -> dict[str, Any] | None:
    """Return a SYNC_IO_IN_ASYNC alert for the first blocking call inside an ``async def``."""
    for sub in ast.walk(node):
        if (
            isinstance(sub, ast.Call)
            and isinstance(sub.func, ast.Attribute)
            and sub.func.attr in _SYNC_IO_FUNCS
            and isinstance(sub.func.value, ast.Name)
            and sub.func.value.id in _SYNC_IO_MODS
        ):
            return {
                "rule": "SYNC_IO_IN_ASYNC",
                "severity": "WARN",
                "path": norm,
                "detail": f"Blocking `{sub.func.value.id}.{sub.func.attr}()` inside `async def {node.name}`",
            }
    return None


def _file_alerts(norm: str, text: str, known_pkgs: set[str], local_tops: set[str]) -> list[dict[str, Any]]:
    """Run the per-file checks: suppression spam, syntax errors, phantom imports, sync I/O in async."""
    alerts: list[dict[str, Any]] = []
    noqa_cnt = len(re.findall(r"#\s*(?:noqa|type:\s*ignore)", text))
    if noqa_cnt >= 6:
        alerts.append(
            {
                "rule": "SUPPRESSION_SPAM",
                "severity": "WARN",
                "path": norm,
                "detail": f"{noqa_cnt} `# noqa`/`# type: ignore` suppressions",
            }
        )
    try:
        tree = ast.parse(text, filename=norm)
    except SyntaxError:
        alerts.append({"rule": "SYNTAX_ERROR", "severity": "BLOCK", "path": norm, "detail": "Python syntax error"})
        return alerts
    for node in ast.walk(tree):
        alert: dict[str, Any] | None = None
        if known_pkgs and isinstance(node, (ast.Import, ast.ImportFrom)):
            alert = _phantom_import_alert(node, norm, local_tops, known_pkgs)
        elif isinstance(node, ast.AsyncFunctionDef):
            alert = _sync_io_alert(node, norm)
        if alert is not None:
            alerts.append(alert)
    return alerts


def _removed_assert_alert(project_dir: Path, files: list[str], base: str) -> dict[str, Any] | None:
    """Return an ASSERT_REMOVAL alert when the git diff against ``base`` deletes ``assert`` statements."""
    try:
        safe_base = safe_git_ref(base, "HEAD")
        safe_files = safe_git_paths(files[:15])
    except ValueError:
        logger.debug("unsafe git argument; skipping assert-removal check", exc_info=True)
        return None
    cmd = ["diff", "-U0", "--end-of-options", safe_base]
    proc = run_git(project_dir, [*cmd, "--", *safe_files] if safe_files else cmd, timeout=5)
    if proc is None or proc.returncode != 0:
        return None
    removed_asserts = sum(
        1
        for ln in proc.stdout.splitlines()
        if ln.startswith("-") and not ln.startswith("---") and re.match(r"-\s*assert\b", ln)
    )
    if removed_asserts <= 0:
        return None
    return {
        "rule": "ASSERT_REMOVAL",
        "severity": "WARN",
        "path": "git_diff",
        "detail": f"{removed_asserts} `assert` statement(s) removed in diff against `{base}`.",
    }


def ai_slop_and_cheat_guard(project_dir: Path, files: list[str], base: str, data_dir: Path) -> list[dict[str, Any]]:
    """Detect phantom imports, sync I/O in async def, removed asserts, and noqa/type:ignore spam."""
    alerts: list[dict[str, Any]] = []
    known_pkgs = _load_known_packages(data_dir)
    # Local top-level packages in repo
    local_tops = {p.name for p in project_dir.iterdir() if p.is_dir() and not p.name.startswith(".")} | set(
        _LOCAL_TOP_DEFAULTS
    )

    for rel in files[:25]:
        norm = rel.replace("\\", "/").lstrip("./")
        if "frozen/" in norm.lower():
            continue
        fpath = project_dir / norm
        if not fpath.is_file() or fpath.suffix.lower() != ".py":
            continue
        try:
            text = fpath.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        alerts.extend(_file_alerts(norm, text, known_pkgs, local_tops))

    removed = _removed_assert_alert(project_dir, files, base)
    if removed is not None:
        alerts.append(removed)
    return alerts[:20]
