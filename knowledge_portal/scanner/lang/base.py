"""Shared state and helpers for the per-language polyglot parsers."""

from __future__ import annotations

import re
from typing import Any


def sanitize_id(s: str) -> str:
    """Replace every character that is not alphanumeric or underscore with ``_``."""
    return re.sub(r"[^a-zA-Z0-9_]", "_", s)


class ParserBase:
    """Accumulator state shared by every language mixin (set up by PolyglotScanner)."""

    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    db_tables: dict[str, dict[str, Any]]
    process_flows: list[dict[str, Any]]
