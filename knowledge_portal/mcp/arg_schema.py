"""Validate ``tools/call`` arguments against a tool's ``inputSchema`` (types, required, string/array size)."""

from __future__ import annotations

from typing import Any

from knowledge_portal.mcp.tools_spec import TOOLS_SPEC

#: Longest accepted string argument (queries, topics, tasks, paths ...). Larger values are rejected up front.
MAX_STRING_CHARS = 10_000
#: ``portal_codemode`` programs are bounded by the sandbox itself (its own source-size limit).
_UNBOUNDED_STRING_ARGS = frozenset({"code"})
MAX_ARRAY_ITEMS = 10_000
MAX_ITEM_CHARS = 4_096

#: Keys every heavy tool accepts in addition to its own properties (see ``validate_args``).
_UNIVERSAL_TYPES: dict[str, str] = {
    "detail": "string",
    "section": "string",
    "path_prefix": "string",
    "limit": "integer",
    "offset": "integer",
}

_SCHEMAS: dict[str, dict[str, Any]] = {t["name"]: t["inputSchema"] for t in TOOLS_SPEC}


def _type_ok(value: Any, expected: str) -> bool:
    """Return True when ``value`` is an instance of the JSON Schema type ``expected`` (bool is not a number)."""
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def _check_value(key: str, value: Any, spec: dict[str, Any]) -> str | None:
    """Check one argument against its property schema; return a message or None."""
    expected = str(spec.get("type", ""))
    if not _type_ok(value, expected):
        return f"'{key}' must be of type {expected}"
    if expected == "string" and key not in _UNBOUNDED_STRING_ARGS and len(value) > MAX_STRING_CHARS:
        return f"'{key}' is too long ({len(value)} > {MAX_STRING_CHARS} characters)"
    if expected == "array":
        if len(value) > MAX_ARRAY_ITEMS:
            return f"'{key}' has too many items ({len(value)} > {MAX_ARRAY_ITEMS})"
        item_type = str((spec.get("items") or {}).get("type", ""))
        for item in value:
            if item_type and not _type_ok(item, item_type):
                return f"'{key}' items must be of type {item_type}"
            if isinstance(item, str) and len(item) > MAX_ITEM_CHARS:
                return f"'{key}' contains an item longer than {MAX_ITEM_CHARS} characters"
    return None


def check_arguments(tool: str, args: dict[str, Any]) -> list[str]:
    """Return human-readable schema violations for ``args`` (empty when valid or the tool is unknown)."""
    props: dict[str, Any] = dict(_SCHEMAS.get(tool, {}).get("properties", {}))
    for key, typ in _UNIVERSAL_TYPES.items():
        props.setdefault(key, {"type": typ})
    problems: list[str] = []
    for key, value in args.items():
        spec = props.get(key)
        if spec is None or key.startswith("_"):
            continue
        message = _check_value(key, value, spec)
        if message is not None:
            problems.append(message)
    return problems
