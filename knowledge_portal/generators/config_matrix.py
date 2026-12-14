"""
Knowledge Portal — Config, Environment & Feature Flag Matrix (ADR-078).
100% Python stdlib zero-dependency scanner.

SECURITY INVARIANT (ABSOLUTE):
NEVER opens or reads real `.env`, `.env.local`, `.env.prod`, or secret files.
Reads ONLY `.env.example` / `.env.sample` / `.env.template`, `docker-compose*.yml`,
and variable NAMES referenced in source code (Python AST + JS/TS regex).
Strictly enforces P4 Gate (excludes frozen/).
"""

from __future__ import annotations

from knowledge_portal.core import astcache
import ast
import json
import os
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from knowledge_portal.core.log import get_logger

logger = get_logger(__name__)

_IGNORE_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        "dist",
        "build",
        ".venv",
        "venv",
        "__pycache__",
        ".idea",
        ".vscode",
        "target",
        "vendor",
        "bin",
        "obj",
        "frozen",
    }
)
_ENV_EXAMPLE_NAMES = frozenset({".env.example", ".env.sample", ".env.template", "env.example"})
_JS_ENV_RE = re.compile(r"\b(?:process\.env|import\.meta\.env)\.([A-Z][A-Z0-9_]{2,})\b")
_COMPOSE_ENV_RE = re.compile(r"^\s*-?\s*([A-Z][A-Z0-9_]{2,})\s*[:=]")
_FLAG_PREFIXES = ("FEATURE_", "ENABLE_", "FF_", "FLAG_", "USE_", "BETA_")
_FLAG_SDK_RE = re.compile(
    r"""(?:is_enabled|variation|bool_variation|get_flag|feature_enabled)\s*\(\s*["']([a-zA-Z0-9_.-]{3,60})["']"""
)

# ADR-080 P0.1: Runtime built-in env vars (Vite, Node, CI, POSIX/Python) excluded from UNDOCUMENTED drift
_BUILTIN_ENV_ALLOWLIST = frozenset(
    {
        # Vite / Bundler built-ins
        "DEV",
        "PROD",
        "MODE",
        "BASE_URL",
        "SSR",
        # Node / Runtime / CI built-ins
        "NODE_ENV",
        "TZ",
        "PORT",
        "DEBUG",
        "CI",
        "GITHUB_ACTIONS",
        "GITHUB_SHA",
        "GITHUB_REF",
        "GITHUB_WORKSPACE",
        "GITHUB_REPOSITORY",
        # POSIX / OS / Python runtime built-ins
        "PATH",
        "HOME",
        "USER",
        "USERNAME",
        "PWD",
        "SHELL",
        "HOSTNAME",
        "TERM",
        "LANG",
        "LC_ALL",
        "TMPDIR",
        "TEMP",
        "TMP",
        "PYTHONPATH",
        "PYTHONUNBUFFERED",
        "VIRTUAL_ENV",
        "PYTEST_CURRENT_TEST",
    }
)


def _is_ignored(rel: str) -> bool:
    """True for ignored dirs, frozen paths and test files."""
    parts = [p.lower() for p in rel.replace("\\", "/").split("/")]
    return any(p in _IGNORE_DIRS or p.startswith(".") for p in parts[:-1]) or "frozen" in parts


_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,}$")


def _env_call(node: ast.Call) -> tuple[str, int, str | None] | None:
    """os.getenv("VAR", "default") or os.environ.get("VAR", ...)."""
    if not isinstance(node.func, ast.Attribute):
        return None
    attr = node.func.attr
    if not (
        attr in ("getenv", "get")
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    ):
        return None
    recv_src = ast.unparse(node.func.value) if hasattr(ast, "unparse") else ""
    if not ((attr == "getenv" and "os" in recv_src) or (attr == "get" and "environ" in recv_src)):
        return None
    vname = node.args[0].value.strip()
    if not _ENV_NAME_RE.match(vname):
        return None
    default_v: str | None = None
    if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
        default_v = str(node.args[1].value)[:32]
    return vname, getattr(node, "lineno", 1), default_v


def _env_subscript(node: ast.Subscript) -> tuple[str, int, str | None] | None:
    """os.environ["VAR"]."""
    if not (isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str)):
        return None
    val_src = ast.unparse(node.value) if hasattr(ast, "unparse") else ""
    if "environ" not in val_src:
        return None
    vname = node.slice.value.strip()
    if not _ENV_NAME_RE.match(vname):
        return None
    return vname, getattr(node, "lineno", 1), None


def _prefix_from_model_config(item: ast.Assign, env_prefix: str) -> str:
    """model_config = SettingsConfigDict(env_prefix="...") or {"env_prefix": "..."}."""
    for tgt in item.targets:
        if isinstance(tgt, ast.Name) and tgt.id == "model_config":
            if isinstance(item.value, ast.Call):
                for kw in item.value.keywords:
                    if (
                        kw.arg == "env_prefix"
                        and isinstance(kw.value, ast.Constant)
                        and isinstance(kw.value.value, str)
                    ):
                        env_prefix = kw.value.value.strip().upper()
            elif isinstance(item.value, ast.Dict):
                for dk, dv in zip(item.value.keys, item.value.values, strict=False):
                    if (
                        isinstance(dk, ast.Constant)
                        and dk.value == "env_prefix"
                        and isinstance(dv, ast.Constant)
                        and isinstance(dv.value, str)
                    ):
                        env_prefix = dv.value.strip().upper()
    return env_prefix


def _prefix_from_config_class(item: ast.ClassDef, env_prefix: str) -> str:
    """class Config: env_prefix = "..."."""
    for c_item in item.body:
        if (
            isinstance(c_item, ast.Assign)
            and isinstance(c_item.value, ast.Constant)
            and isinstance(c_item.value.value, str)
        ):
            for tgt in c_item.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "env_prefix":
                    env_prefix = c_item.value.value.strip().upper()
    return env_prefix


def _settings_env_prefix(node: ast.ClassDef) -> str:
    """Env prefix of a pydantic settings class (``env_prefix`` in its config)."""
    env_prefix = ""
    for item in node.body:
        if isinstance(item, ast.Assign):
            env_prefix = _prefix_from_model_config(item, env_prefix)
        elif isinstance(item, ast.ClassDef) and item.name == "Config":
            env_prefix = _prefix_from_config_class(item, env_prefix)
    return env_prefix


def _field_alias(item: ast.AnnAssign) -> str | None:
    """Alias of a settings field (``alias=``/``validation_alias=``), if any."""
    if isinstance(item.value, ast.Call):
        for kw in item.value.keywords:
            if (
                kw.arg in ("validation_alias", "alias")
                and isinstance(kw.value, ast.Constant)
                and isinstance(kw.value.value, str)
            ):
                return kw.value.value.strip().upper()
    return None


def _settings_fields(node: ast.ClassDef) -> list[tuple[str, int, str | None]]:
    """Pydantic BaseSettings class fields (with env_prefix & Field validation_alias support)."""
    bases = [ast.unparse(b) if hasattr(ast, "unparse") else "" for b in node.bases]
    if not any("BaseSettings" in b for b in bases):
        return []
    env_prefix = _settings_env_prefix(node)
    out: list[tuple[str, int, str | None]] = []
    for item in node.body:
        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            nm = item.target.id
            if not nm.startswith("_") and nm != "model_config":
                alias_name = _field_alias(item)
                full_name = alias_name if alias_name else f"{env_prefix}{nm.upper()}"
                out.append((full_name, getattr(item, "lineno", 1), "settings"))
    return out


def _extract_py_env_vars(src: str) -> tuple[list[tuple[str, int, str | None]], list[tuple[str, int]]]:
    """Extract (var_name, lineno, default_hint) and SDK feature flags via Python AST."""
    found: list[tuple[str, int, str | None]] = []
    flags: list[tuple[str, int]] = []
    try:
        tree = astcache.parse(src)
    except (SyntaxError, ValueError, RecursionError) as exc:
        logger.debug("env-var scan: source not parsable: %s", exc)
        return found, flags

    for node in astcache.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            hit = _env_call(node)
            if hit is not None:
                found.append(hit)
        elif (
            isinstance(node, ast.Subscript)
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, str)
        ):
            sub_hit = _env_subscript(node)
            if sub_hit is not None:
                found.append(sub_hit)
        elif isinstance(node, ast.ClassDef):
            found.extend(_settings_fields(node))

    for lineno, line in enumerate(src.splitlines(), 1):
        flags.extend((m.group(1), lineno) for m in _FLAG_SDK_RE.finditer(line))
    return found, flags


@dataclass
class _ConfigScan:
    """Env-var usage collected from code, example files and compose files."""

    code_refs: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: defaultdict(list))
    example_vars: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    compose_vars: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    sdk_flags: list[dict[str, Any]] = field(default_factory=list)
    scanned: int = 0


def _scan_example_file(scan: _ConfigScan, fpath: Path, rel: str) -> None:
    """Collect variable names from a ``.env.example``-style file."""
    try:
        for line in fpath.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k = s.split("=", 1)[0].strip().removeprefix("export ").strip()
            if re.match(r"^[A-Z][A-Z0-9_]{1,}$", k):
                scan.example_vars[k].append(rel)
    except OSError:
        pass


def _scan_compose_file(scan: _ConfigScan, fpath: Path, rel: str) -> None:
    """Collect environment variables from a docker-compose file."""
    try:
        for line in fpath.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = _COMPOSE_ENV_RE.match(line)
            if m:
                scan.compose_vars[m.group(1)].append(rel)
    except OSError:
        pass


def _is_scannable_source(fname: str, rel: str, ext: str) -> bool:
    """True for scannable source files (Python, JS/TS, Vue; not minified, test or declaration files)."""
    if ext not in (".py", ".ts", ".tsx", ".js", ".jsx", ".vue"):
        return False
    if fname.endswith((".min.js", ".bundle.js", ".d.ts")):
        return False
    return not any(h in f"/{rel.lower()}" for h in ("/tests/", "/test/", "/test_", "_test.py", ".spec.", ".test."))


def _scan_source_file(scan: _ConfigScan, fpath: Path, rel: str, ext: str) -> None:
    """Collect env-var reads and SDK feature flags from one source file."""
    try:
        if fpath.stat().st_size > 400_000:
            return
        src = fpath.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    scan.scanned += 1

    if ext == ".py":
        py_vars, py_flags = _extract_py_env_vars(src)
        for vname, ln, dflt in py_vars:
            scan.code_refs[vname].append({"file": rel, "line": ln, "default": dflt})
        for fl, ln in py_flags:
            scan.sdk_flags.append({"flag": fl, "file": rel, "line": ln, "kind": "sdk"})
        return
    for lineno, line in enumerate(src.splitlines(), 1):
        for m in _JS_ENV_RE.finditer(line):
            scan.code_refs[m.group(1)].append({"file": rel, "line": lineno, "default": None})
        for m in _FLAG_SDK_RE.finditer(line):
            scan.sdk_flags.append({"flag": m.group(1), "file": rel, "line": lineno, "kind": "sdk"})


def _scan_config_files(project_dir: Path, max_files: int) -> _ConfigScan:
    """Walk the project and collect configuration usage."""
    scan = _ConfigScan()
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORE_DIRS and not d.startswith("."))
        for fname in files:
            if scan.scanned >= max_files:
                break
            fpath = Path(root) / fname
            rel = str(fpath.relative_to(project_dir)).replace("\\", "/")
            if _is_ignored(rel):
                continue

            low_name = fname.lower()
            # NEVER read real .env files! Only explicit example/sample/template files
            if low_name in _ENV_EXAMPLE_NAMES:
                _scan_example_file(scan, fpath, rel)
            elif low_name.startswith("docker-compose") and low_name.endswith((".yml", ".yaml")):
                _scan_compose_file(scan, fpath, rel)
            else:
                ext = os.path.splitext(fname)[1].lower()
                if _is_scannable_source(fname, rel, ext):
                    _scan_source_file(scan, fpath, rel, ext)
    return scan


def _variable_status(name: str, in_code: bool, in_example: bool, in_compose: bool) -> str:
    """Status of a variable: BUILTIN, UNDOCUMENTED, UNUSED or OK."""
    if name in _BUILTIN_ENV_ALLOWLIST and not in_example and not in_compose:
        return "BUILTIN"
    if in_code and not in_example:
        return "UNDOCUMENTED"
    if in_example and not in_code and not in_compose:
        return "UNUSED"
    return "OK"


def _classify_variables(scan: _ConfigScan) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Build the variable matrix rows and per-status counts."""
    all_names = sorted(set(scan.code_refs.keys()) | set(scan.example_vars.keys()) | set(scan.compose_vars.keys()))
    variables: list[dict[str, Any]] = []
    counts = {"UNDOCUMENTED": 0, "UNUSED": 0, "BUILTIN": 0, "OK": 0, "flags": 0}

    for name in all_names:
        in_code = name in scan.code_refs
        in_example = name in scan.example_vars
        in_compose = name in scan.compose_vars
        is_flag = name.startswith(_FLAG_PREFIXES)
        if is_flag:
            counts["flags"] += 1
        status = _variable_status(name, in_code, in_example, in_compose)
        counts[status] += 1
        refs = scan.code_refs.get(name, [])
        variables.append(
            {
                "name": name,
                "in_code": in_code,
                "in_example": in_example,
                "in_compose": in_compose,
                "is_feature_flag": is_flag,
                "status": status,
                "usage_count": len(refs),
                "files": sorted({r["file"] for r in refs})[:8],
                "example_files": sorted(set(scan.example_vars.get(name, []))),
                "compose_files": sorted(set(scan.compose_vars.get(name, []))),
            }
        )

    # Sort drift issues first
    order = {"UNDOCUMENTED": 0, "UNUSED": 1, "OK": 2, "BUILTIN": 3}
    variables.sort(key=lambda v: (order.get(v["status"], 4), -int(v["usage_count"]), v["name"]))
    return variables, counts


def generate_config_matrix(project_dir: Path, data_dir: Path, max_files: int = 2500) -> dict[str, Any]:
    """Build Config, Environment & Feature Flag Matrix (never reads real .env files)."""
    project_dir = Path(project_dir).resolve()
    data_dir = Path(data_dir)

    scan = _scan_config_files(project_dir, max_files)
    variables, counts = _classify_variables(scan)
    sdk_flags = scan.sdk_flags

    payload: dict[str, Any] = {
        "generated_at": time.time(),
        "summary": {
            "total_variables": len(variables),
            "undocumented_count": counts["UNDOCUMENTED"],
            "unused_count": counts["UNUSED"],
            "builtin_count": counts["BUILTIN"],
            "feature_flags_count": counts["flags"] + len({f["flag"] for f in sdk_flags}),
            "files_scanned": scan.scanned,
        },
        "variables": variables[:400],
        "sdk_feature_flags": sdk_flags[:100],
    }

    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "config-matrix.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (data_dir / "config_matrix.js").write_text(f"window.CONFIG_MATRIX = {json.dumps(payload)};\n", encoding="utf-8")
    return payload
