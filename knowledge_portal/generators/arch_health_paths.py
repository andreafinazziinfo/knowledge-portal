"""Path predicates shared by the architectural health modules."""

from __future__ import annotations

_DENY_SEGMENTS = ("frozen", ".git", "node_modules", "__pycache__")


def _is_denied(path_str: str) -> bool:
    """True when any path segment is in the deny list (vendor, build, test output, ...)."""
    parts = [p.lower() for p in path_str.replace("\\", "/").split("/")]
    return any(seg in _DENY_SEGMENTS for seg in parts)
