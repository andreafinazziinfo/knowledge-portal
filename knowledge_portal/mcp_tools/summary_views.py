"""Summary-view dispatcher: tries each extractor part, then the generic fallback."""

from __future__ import annotations

from typing import Any

from knowledge_portal.mcp_tools.summary_views_a import summary_part_a
from knowledge_portal.mcp_tools.summary_views_b import summary_part_b


def build_summary_view(tool_name: str, data: dict[str, Any]) -> dict[str, Any]:
    """Tool-specific summary extractors keeping default responses <= 800 tokens."""
    for part in (summary_part_a, summary_part_b):
        res = part(tool_name, data)
        if res is not None:
            return res

    # Generic summary fallback
    out: dict[str, Any] = {"_detail": "summary"}
    for k, v in data.items():
        if isinstance(v, list):
            out[f"{k}_count"] = len(v)
            out[k] = v[:5]
        elif isinstance(v, dict) and len(v) > 15:
            out[f"{k}_keys_count"] = len(v)
        else:
            out[k] = v
    out["_drilldown_hint"] = "Pass detail='compact' or detail='full' for complete data."
    return out

