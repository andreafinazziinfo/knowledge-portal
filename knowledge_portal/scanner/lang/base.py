"""Shared state and helpers for the per-language polyglot parsers."""

from __future__ import annotations

import re
from typing import Any, Dict, List


def sanitize_id(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "_", s)


class ParserBase:
    """Accumulator state shared by every language mixin (set up by PolyglotScanner)."""

    nodes: List[Dict[str, Any]]
    edges: List[Dict[str, Any]]
    db_tables: Dict[str, Dict[str, Any]]
    process_flows: List[Dict[str, Any]]
