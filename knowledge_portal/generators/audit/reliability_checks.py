"""Pure helper checks used by the reliability AST scanner (no traversal state)."""

from __future__ import annotations

from knowledge_portal.core import astcache
import ast
from typing import Any

from knowledge_portal.generators.audit.reliability_rules import (
    _ASYNC_BLOCKING_OS,
    _ASYNC_BLOCKING_PATH_METHODS,
    _ASYNC_BLOCKING_SHUTIL,
    _ASYNC_BLOCKING_SUBPROCESS,
    _AUTH_PARAM_HINTS,
    _HTTP_TIMEOUT_CALLS,
    _call_name_parts,
)

_FuncNode = ast.FunctionDef | ast.AsyncFunctionDef
_LOG_RECEIVER_HINTS = ("log", "logger", "logging", "sentry")
_LOG_FUNCS = ("exception", "error", "warning", "warn")


def _runtime_finding(severity: str, rule: str, rel: str, line: int, detail: str, remediation: str) -> dict[str, Any]:
    """Build one runtime-bug finding in the shared v2 finding shape."""
    return {
        "language": "python",
        "severity": severity,
        "rule": rule,
        "path": rel,
        "line": line,
        "detail": detail,
        "remediation": remediation,
    }


def _is_mutable_default(d: ast.AST) -> bool:
    """True for mutable default values (list/dict/set literals or constructor calls)."""
    if isinstance(d, (ast.List, ast.Dict, ast.Set)):
        return True
    return bool(isinstance(d, ast.Call) and isinstance(d.func, ast.Name) and d.func.id in ("list", "dict", "set"))


def _extract_target_names(target: ast.AST) -> set[str]:
    """Names bound by an assignment/for target (tuples and lists are unpacked)."""
    names: set[str] = set()
    if isinstance(target, ast.Name):
        names.add(target.id)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            names.update(_extract_target_names(elt))
    return names


def _has_close_call(fn_node: ast.AST) -> bool:
    """True when the function body calls ``.close()`` on anything."""
    return any(
        isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "close"
        for sub in ast.walk(fn_node)
    )


def _is_resource_open_call(call: ast.Call) -> str | None:
    """Name the resource-opening call (open, sqlite3.connect, httpx.Client, NamedTemporaryFile) or None."""
    recv, fname = _call_name_parts(call)
    if recv == "" and fname == "open":
        return "open()"
    if recv == "sqlite3" and fname == "connect":
        return "sqlite3.connect()"
    if recv == "httpx" and fname in ("client", "asyncclient"):
        return f"httpx.{call.func.attr}()" if isinstance(call.func, ast.Attribute) else "httpx.Client()"
    if recv == "tempfile" and fname == "namedtemporaryfile":
        return "tempfile.NamedTemporaryFile()"
    return None


def _all_defaults(fn: _FuncNode) -> list[ast.expr]:
    """All positional and keyword-only default expressions of a function."""
    return list(fn.args.defaults) + [d for d in fn.args.kw_defaults if d is not None]


def _classify_blocking_call(recv: str, fname: str) -> str | None:
    """Name of the blocking call (for use inside ``async def``) or None."""
    if recv == "time" and fname == "sleep":
        return "time.sleep"
    if recv in ("requests", "httpx") and fname in _HTTP_TIMEOUT_CALLS:
        return f"{recv}.{fname}"
    if recv == "" and fname == "open":
        return "open"
    if recv == "subprocess" and fname in _ASYNC_BLOCKING_SUBPROCESS:
        return f"subprocess.{fname}"
    if recv == "os" and fname in _ASYNC_BLOCKING_OS:
        return f"os.{fname}"
    if fname == "urlopen":
        return f"{recv}.urlopen" if recv else "urlopen"
    if recv in ("psycopg2", "sqlite3") and fname == "connect":
        return f"{recv}.connect"
    if recv == "shutil" and fname in _ASYNC_BLOCKING_SHUTIL:
        return f"shutil.{fname}"
    if fname in _ASYNC_BLOCKING_PATH_METHODS:
        return f"Path.{fname}"
    return None


def collect_routers(tree: ast.Module) -> tuple[set[str], set[str]]:
    """ADR-080 P0.1: module-level APIRouter/FastAPI instances and router-level ``dependencies=``."""
    declared: set[str] = set()
    protected: set[str] = set()
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Call):
            _, cname = _call_name_parts(stmt.value)
            if cname in ("apirouter", "fastapi"):
                has_deps = any(kw.arg == "dependencies" for kw in stmt.value.keywords)
                for tgt in stmt.targets:
                    if isinstance(tgt, ast.Name):
                        declared.add(tgt.id.lower())
                        if has_deps:
                            protected.add(tgt.id.lower())
        elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            _, cname = _call_name_parts(stmt.value)
            if (
                cname == "include_router"
                and stmt.value.args
                and any(kw.arg == "dependencies" for kw in stmt.value.keywords)
                and isinstance(stmt.value.args[0], ast.Name)
            ):
                rname = stmt.value.args[0].id.lower()
                declared.add(rname)
                protected.add(rname)
    return declared, protected


def scan_test_smells(tree: ast.Module, rel: str, test_smells: list[dict[str, Any]]) -> None:
    """Test-file smells: skipped tests, ``time.sleep`` and tests without assertions."""
    for node in astcache.walk(tree):
        if not (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")):
            continue
        lineno = getattr(node, "lineno", 1)
        for dec in node.decorator_list:
            if "skip" in ast.unparse(dec).lower():
                test_smells.append(
                    {"rule": "SKIPPED_TEST", "path": rel, "line": lineno, "detail": f"{node.name} is skipped"}
                )
                break
        has_assertion = False
        for sub in astcache.walk(node):
            if isinstance(sub, ast.Assert):
                has_assertion = True
            elif isinstance(sub, ast.Call):
                recv, fname = _call_name_parts(sub)
                if fname in ("raises", "warns", "fail") or fname.startswith("assert"):
                    has_assertion = True
                if recv == "time" and fname == "sleep":
                    test_smells.append(
                        {
                            "rule": "SLEEP_IN_TEST",
                            "path": rel,
                            "line": getattr(sub, "lineno", lineno),
                            "detail": f"time.sleep() inside {node.name}",
                        }
                    )
        if not has_assertion:
            test_smells.append(
                {
                    "rule": "ASSERT_LESS_TEST",
                    "path": rel,
                    "line": lineno,
                    "detail": f"{node.name} has no assert / pytest.raises",
                }
            )


def _logs_or_raises(handler: ast.ExceptHandler) -> bool:
    """True when the handler body re-raises or calls a logger-like function."""
    for sub in ast.walk(handler):
        if isinstance(sub, ast.Raise):
            return True
        if isinstance(sub, ast.Call):
            r_sub, f_sub = _call_name_parts(sub)
            if any(h in r_sub for h in _LOG_RECEIVER_HINTS) or f_sub in _LOG_FUNCS:
                return True
    return False


def _has_auth_signature(node: _FuncNode) -> bool:
    """Auth-like parameter names or ``Depends()``/``Security()`` defaults on a route function."""
    arg_names = [a.arg.lower() for a in node.args.args + node.args.kwonlyargs]
    if any(any(h in an for h in _AUTH_PARAM_HINTS) for an in arg_names):
        return True
    for d in _all_defaults(node):
        if isinstance(d, ast.Call) and _call_name_parts(d)[1] in ("depends", "security"):
            return True
    return False
