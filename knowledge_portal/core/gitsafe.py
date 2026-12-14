"""Validation helpers for external input that ends up as a git command-line argument.

Refs and pathspecs supplied by HTTP/MCP/CLI callers must never be interpreted by git
as options (``--output=/tmp/x``, ``--upload-pack=...``) nor contain control characters.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/~^@{}-]{0,200}$")
MAX_PATHSPECS = 200


def safe_git_ref(ref: object, default: str = "HEAD") -> str:
    """Return ``ref`` (or ``default`` when empty/None) if it is a conservative git revision.

    Raises ValueError for anything starting with '-', containing whitespace, NUL, ':',
    '..', backslashes or other characters outside the strict allowlist.
    """
    if ref is None or (isinstance(ref, str) and not ref.strip()):
        value = default
    elif isinstance(ref, str):
        value = ref
    else:
        raise ValueError("Invalid git ref: must be a string")
    if not _REF_RE.fullmatch(value) or ".." in value or value.endswith("/") or value.endswith(".lock"):
        raise ValueError("Invalid git ref")
    return value


def safe_git_paths(paths: Iterable[object] | None) -> list[str]:
    """Validate pathspecs passed after ``--``: no leading '-', no NUL/newlines, bounded count."""
    out: list[str] = []
    for p in paths or []:
        if not isinstance(p, str):
            raise ValueError("Invalid path: must be a string")
        s = p.strip()
        if not s:
            continue
        if s.startswith("-") or "\x00" in s or "\n" in s or "\r" in s or len(s) > 1024:
            raise ValueError("Invalid path")
        out.append(s)
        if len(out) > MAX_PATHSPECS:
            raise ValueError("Too many paths")
    return out
