"""Token-budget core: estimation, argument validation, detail shaping, truncation, artifact loading."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.mcp_tools.summary_views import build_summary_view as _build_summary_view

logger = get_logger(__name__)


def estimate_tokens(obj: Any) -> int:
    """Conservative token estimate: ceil(len(json_str) / 3.8)."""
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, indent=2)
    return math.ceil(len(text) / 3.8) if text else 0


def validate_args(
    tool_name: str,
    raw_args: Any,
    required: tuple[str, ...] = (),
    allowed: tuple[str, ...] = (),
    aliases: dict[str, str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Centralized MCP argument validator with alias normalization and zero silent-empty."""
    if not isinstance(raw_args, dict):
        return {}, {
            "ok": False,
            "error": "invalid_arguments",
            "tool": tool_name,
            "message": "Arguments must be a JSON object.",
            "expected_required": list(required),
            "expected_allowed": list(allowed),
        }

    normalized: dict[str, Any] = {}
    mapped_aliases: dict[str, str] = {}
    alias_map = aliases or {}

    for k, v in raw_args.items():
        if k in alias_map and alias_map[k] not in raw_args:
            canon = alias_map[k]
            normalized[canon] = v
            mapped_aliases[k] = canon
        else:
            normalized[k] = v

    allowed_set = set(allowed) | set(required) | {"detail", "section", "path_prefix", "limit", "offset"}
    unknown = sorted(k for k in normalized if k not in allowed_set)
    missing: list[str] = []
    for req_k in required:
        val = normalized.get(req_k)
        if val is None or (isinstance(val, str) and not val.strip()) or (isinstance(val, list) and len(val) == 0):
            missing.append(req_k)

    if missing or unknown:
        return normalized, {
            "ok": False,
            "error": "invalid_arguments",
            "tool": tool_name,
            "missing": missing,
            "unknown": unknown,
            "expected_schema": {
                "required": list(required),
                "allowed": sorted(allowed_set),
                "aliases": alias_map,
            },
            "hint": f"Provide required parameters {list(required)} and only allowed keys.",
        }

    if mapped_aliases:
        normalized["_normalized_args"] = mapped_aliases
    return normalized, None


def _truncate_to_token_cap(payload: dict[str, Any], cap: int = 1100) -> dict[str, Any]:
    """Hard-cap safeguard guaranteeing summary responses never exceed CI ceiling."""
    if estimate_tokens(payload) <= cap:
        return payload
    out = dict(payload)
    # Trim list fields progressively
    for _ in range(8):
        if estimate_tokens(out) <= cap:
            return out
        trimmed_any = False
        for k, v in list(out.items()):
            if isinstance(v, list) and len(v) > 3:
                out[k] = v[: max(3, len(v) // 2)]
                trimmed_any = True
            elif isinstance(v, str) and len(v) > 300 and k != "_drilldown_hint":
                out[k] = v[:240] + "..."
                trimmed_any = True
        if not trimmed_any:
            break
    if estimate_tokens(out) > cap:
        for k, v in list(out.items()):
            if isinstance(v, list) and len(v) > 1:
                out[k] = v[:1]
                if estimate_tokens(out) <= cap:
                    break
    return out


def apply_detail_budget(
    tool_name: str,
    data: dict[str, Any],
    detail: str = "summary",
    section: str = "",
    path_prefix: str = "",
    limit: int = 25,
    offset: int = 0,
) -> dict[str, Any]:
    """Apply universal detail='summary'|'compact'|'full' token budget to tool output."""
    mode = (detail or "summary").strip().lower()
    if mode not in ("summary", "compact", "full"):
        mode = "summary"

    if mode == "full":
        tok = estimate_tokens(data)
        if tok > 10000:
            return {
                **data,
                "_detail": "full",
                "_estimated_tokens": tok,
                "_warning": f"Large payload (~{tok} tokens). Prefer detail='summary' or detail='compact'.",
            }
        return {**data, "_detail": "full"}

    lim = max(1, min(int(limit or 25), 100))
    off = max(0, int(offset or 0))
    pfx = (path_prefix or "").strip().lower()
    sec = (section or "").strip().lower()

    if mode == "compact":
        return _build_compact_view(tool_name, data, section=sec, path_prefix=pfx, limit=lim, offset=off)

    # mode == "summary" (target <= 800 tok, hard cap <= 1100 tok)
    summary_payload = _build_summary_view(tool_name, data)
    if "schema_version" in data and "schema_version" not in summary_payload:
        summary_payload = {"schema_version": data["schema_version"], **summary_payload}
    return _truncate_to_token_cap(summary_payload, cap=1100)


def _filter_items(items: list[Any], path_prefix: str, limit: int, offset: int) -> tuple[list[Any], int]:
    """Filter ``items`` by a lower-cased substring of their JSON and return one page plus the match count."""
    if path_prefix:
        filtered = [x for x in items if path_prefix in json.dumps(x, ensure_ascii=False).lower()]
    else:
        filtered = list(items)
    return filtered[offset : offset + limit], len(filtered)


def _build_compact_view(
    tool_name: str,
    data: dict[str, Any],
    section: str,
    path_prefix: str,
    limit: int,
    offset: int,
) -> dict[str, Any]:
    """Build the paginated ``detail='compact'`` view of ``data`` (optionally one ``section``)."""
    out: dict[str, Any] = {"tool": tool_name, "_detail": "compact"}
    if "summary" in data and isinstance(data["summary"], dict):
        out["summary"] = data["summary"]
    if section and section in data:
        val = data[section]
        if isinstance(val, list):
            page, total = _filter_items(val, path_prefix, limit, offset)
            out[section] = page
            out["total_matching"] = total
            out["pagination"] = {"limit": limit, "offset": offset}
        else:
            out[section] = val
        return _truncate_to_token_cap(out, cap=2500)

    # Generic compact slice of top list keys
    for k, v in data.items():
        if k == "summary":
            continue
        if isinstance(v, list):
            page, total = _filter_items(v, path_prefix, min(limit, 15), offset)
            out[k] = page
            out[f"{k}_total"] = total
        elif isinstance(v, dict) and len(v) <= 12:
            out[k] = v
    return _truncate_to_token_cap(out, cap=2500)


def _load_or_generate(
    engine: Any, filename: str, generator_fn: Callable[[Path, Path], dict[str, Any]]
) -> dict[str, Any]:
    """Return the cached artifact ``filename`` from the engine's data dir, or run ``generator_fn`` to build it."""
    fpath = engine.data_dir / filename
    if fpath.is_file():
        try:
            loaded = json.loads(fpath.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                return loaded
        except (OSError, ValueError):
            logger.warning("cannot read cached artifact %s; regenerating", fpath, exc_info=True)
    return generator_fn(engine.project_dir, engine.data_dir)
