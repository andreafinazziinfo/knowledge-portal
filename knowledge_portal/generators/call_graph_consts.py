"""Static name/pattern tables and path predicates used by the call-graph / dead-code analysis."""

from __future__ import annotations

import builtins
import re

_IGNORE_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        "dist",
        "dev-dist",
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
        "coverage",
    }
)


_BUILTINS = frozenset(dir(builtins)) | frozenset(
    {
        "append",
        "extend",
        "get",
        "items",
        "keys",
        "values",
        "update",
        "pop",
        "strip",
        "split",
        "join",
        "replace",
        "lower",
        "upper",
        "startswith",
        "endswith",
        "format",
        "encode",
        "decode",
        "read",
        "write",
        "close",
        "info",
        "debug",
        "warning",
        "error",
        "exception",
        "add",
        "remove",
        "sort",
        "copy",
        "clear",
        "mkdir",
        "exists",
        "is_file",
        "read_text",
        "write_text",
        "loads",
        "dumps",
        "match",
        "search",
        "findall",
        "sub",
    }
)


_SQL_TABLE_RE = re.compile(r"\b(?:FROM|INTO|UPDATE|JOIN)\s+([a-zA-Z_][a-zA-Z0-9_]{2,})", re.IGNORECASE)


_SQL_NOISE = frozenset({"select", "where", "values", "set", "table", "index", "dual", "each"})


_ENTRY_NAMES = frozenset(
    {
        "main",
        "cli",
        "run",
        "app",
        "create_app",
        "lifespan",
        "setup",
        "teardown",
        "setUp",
        "tearDown",
        "do_GET",
        "do_POST",
        "do_PUT",
        "do_DELETE",
        "do_PATCH",
        "do_OPTIONS",
        "do_HEAD",
        "log_message",
        "generic_visit",
        "default",
        "format",
        "emit",
        "filter",
        "handle",
        "to_dict",
        "from_dict",
        "model_dump",
    }
)


_FRAMEWORK_DECORATORS = frozenset(
    {
        "get",
        "post",
        "put",
        "patch",
        "delete",
        "websocket",
        "route",
        "api_route",
        "middleware",
        "exception_handler",
        "on_event",
        "lifespan",
        "task",
        "shared_task",
        "fixture",
        "mark",
        "parametrize",
        "validator",
        "field_validator",
        "model_validator",
        "computed_field",
        "property",
        "classmethod",
        "staticmethod",
        "abstractmethod",
        "overload",
        "contextmanager",
        "asynccontextmanager",
        "cached_property",
        "lru_cache",
        "command",
        "option",
        "argument",
        "group",
        "tool",
        "resource",
        "prompt",
        "receiver",
        "hookimpl",
        "singledispatch",
        "register",
        "wraps",
        "dataclass",
    }
)


_FRAMEWORK_BASES = frozenset(
    {
        "BaseModel",
        "BaseSettings",
        "Enum",
        "IntEnum",
        "StrEnum",
        "Exception",
        "Protocol",
        "ABC",
        "BaseHTTPRequestHandler",
        "SimpleHTTPRequestHandler",
        "NodeVisitor",
        "NodeTransformer",
        "TestCase",
        "TypedDict",
        "NamedTuple",
    }
)


# JS/TS/Vue export & import regexes
_JS_EXPORT_DECL_RE = re.compile(
    r"^\s*export\s+(?:declare\s+)?(?:async\s+)?(?:function|const|let|var|class|type|interface|enum)\s+([A-Za-z_$][A-Za-z0-9_$]*)",
    re.MULTILINE,
)


_JS_NAMED_IMPORT_RE = re.compile(r"import\s+(?:type\s+)?\{([^}]+)\}\s+from\s+['\"]([^'\"]+)['\"]", re.DOTALL)


_JS_REEXPORT_RE = re.compile(r"export\s+(?:type\s+)?\{([^}]+)\}\s+from\s+['\"]([^'\"]+)['\"]", re.DOTALL)


_JS_DEFAULT_IMPORT_RE = re.compile(
    r"import\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*(?:,\s*\{[^}]*\})?\s+from\s+['\"]([^'\"]+)['\"]"
)


_JS_NS_IMPORT_RE = re.compile(r"import\s+\*\s+as\s+([A-Za-z_$][A-Za-z0-9_$]*)\s+from\s+['\"]([^'\"]+)['\"]")


_JS_DYNAMIC_IMPORT_RE = re.compile(r"import\s*\(\s*['\"]([^'\"]+)['\"]\s*\)")


_JS_VUE_TAG_RE = re.compile(r"<([A-Z][A-Za-z0-9]+|[a-z]+-[a-z0-9-]+)[\s/>]")


def _is_test_or_ignored_py(rel: str) -> bool:
    """True for ignored dirs, frozen paths and Python test files."""
    parts = [p.lower() for p in rel.replace("\\", "/").split("/")]
    if any(p in _IGNORE_DIRS or p.startswith(".") for p in parts[:-1]) or "frozen" in parts:
        return True
    low = f"/{rel.lower()}"
    return any(h in low for h in ("/tests/", "/test/", "/test_", "_test.py", "conftest.py"))


def _is_ignored_dir_only(rel: str) -> bool:
    """True when a directory of the path is ignored, hidden or ``frozen``."""
    parts = [p.lower() for p in rel.replace("\\", "/").split("/")]
    return any(p in _IGNORE_DIRS or p.startswith(".") for p in parts[:-1]) or "frozen" in parts
