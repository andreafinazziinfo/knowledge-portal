"""Shared constants and small AST helpers for the Python reliability/SRE scanner (ADR-075)."""

from __future__ import annotations

import ast
import math
import re
from collections import Counter

_SECRET_PLACEHOLDER_HINTS = (
    "example",
    "changeme",
    "your_",
    "dummy",
    "placeholder",
    "xxxx",
    "test_",
    "fake",
    "sample",
    "localhost",
)


_SECRET_VAR_RE = re.compile(r"(?:secret|token|api_?key|passwd|password|private_?key)", re.IGNORECASE)


_PUBLIC_ROUTE_HINTS = (
    "/login",
    "/logout",
    "/auth",
    "/token",
    "/register",
    "/signup",
    "/health",
    "/ready",
    "/webhook",
    "/metrics",
    "/docs",
    "/openapi",
)


_AUTH_PARAM_HINTS = (
    "depends",
    "security",
    "auth",
    "current_user",
    "user",
    "token",
    "api_key",
    "session",
    "permission",
    "guard",
)


_HTTP_TIMEOUT_CALLS = frozenset({"get", "post", "put", "delete", "patch", "request", "head", "options"})


_HTTP_CLIENTS = frozenset({"requests", "httpx"})


_SUBPROCESS_CALLS = frozenset({"run", "call", "check_output", "check_call"})


_DB_QUERY_METHODS = frozenset({"execute", "executemany", "fetchall", "fetchone", "fetchmany", "query", "exec"})


_DB_RECEIVER_HINTS = ("db", "conn", "cursor", "cur", "session", "sess", "engine", "pool", "tx", "repo")


_ASYNC_BLOCKING_PATH_METHODS = frozenset({"read_text", "write_text", "read_bytes", "write_bytes"})


_ASYNC_BLOCKING_SUBPROCESS = frozenset({"run", "call", "check_output", "check_call", "popen"})


_ASYNC_BLOCKING_OS = frozenset({"system", "popen"})


_ASYNC_BLOCKING_SHUTIL = frozenset({"copy", "copy2", "copytree", "rmtree", "move"})


_UNCLOSED_RESOURCE_RECVS = frozenset({"sqlite3", "psycopg2", "httpx", "tempfile"})


def _shannon_entropy(s: str) -> float:
    """Shannon entropy (bits per character) of a string."""
    if not s:
        return 0.0
    counts = Counter(s)
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def _call_name_parts(call: ast.Call) -> tuple[str, str]:
    """Return (receiver_lower, attr_or_func_lower) for an AST Call."""
    fn = call.func
    if isinstance(fn, ast.Name):
        return "", fn.id.lower()
    if isinstance(fn, ast.Attribute):
        attr = fn.attr.lower()
        if isinstance(fn.value, ast.Name):
            return fn.value.id.lower(), attr
        if isinstance(fn.value, ast.Attribute):
            return fn.value.attr.lower(), attr
        return "", attr
    return "", ""


def _is_dynamic_sql_arg(arg: ast.AST) -> bool:
    """True when an SQL argument is built dynamically (f-string, ``+``/``%`` or ``.format``)."""
    if isinstance(arg, ast.JoinedStr):
        return True
    if isinstance(arg, ast.BinOp) and isinstance(arg.op, (ast.Add, ast.Mod)):
        return True
    return bool(isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute) and arg.func.attr == "format")
