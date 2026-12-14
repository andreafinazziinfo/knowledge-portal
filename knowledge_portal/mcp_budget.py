"""
Knowledge Portal — AI-Native Token-Budget Engine, Slicer, Diff/Slop Guard & Handoff (ADR-082 Wave 1).
100% Python stdlib zero-dependency engine shared across MCP servers and HTTP APIs:
- Conservative token estimation (`ceil(len(json) / 3.8)`)
- Universal `detail: "summary" | "compact" | "full"` payload budgeting (summary <= 800 tok target, <= 1200 hard cap)
- Centralized `_validate_args` with alias normalization and zero silent-empty errors
- Deterministic PageRank (15 LOC) + BM25-lite `slice_for_task` with active ADR filtering
- `check_diff` with `_ai_slop_and_cheat_guard` and Change Risk Score (`churn x complexity x blast_radius`)
- `build_handoff_pack` portable cross-agent snapshot (<= 1500 tok)
- `query_test_oracle` fast test selector (<= 500 tok)

This module is a thin backward-compatible facade: the implementation lives in
`knowledge_portal.mcp_tools.*` (budget_core, summary_views*, slicing, diff_guard,
diff_check, handoff, queries). Every previously importable name is re-exported.
"""

from __future__ import annotations

import ast  # noqa: F401
import json  # noqa: F401
import math  # noqa: F401
import re  # noqa: F401
import subprocess  # noqa: F401  (shared module object: patches via this facade reach all callers)
import sys  # noqa: F401
import time  # noqa: F401
from collections import Counter, defaultdict  # noqa: F401
from pathlib import Path  # noqa: F401
from typing import Any  # noqa: F401

from knowledge_portal.core.gitsafe import safe_git_paths, safe_git_ref  # noqa: F401
from knowledge_portal.mcp_tools.budget_core import (  # noqa: F401
    _build_compact_view,
    _build_summary_view,
    _filter_items,
    _load_or_generate,
    _truncate_to_token_cap,
    apply_detail_budget,
    estimate_tokens,
    validate_args,
)
from knowledge_portal.mcp_tools.diff_check import check_diff  # noqa: F401
from knowledge_portal.mcp_tools.diff_guard import (  # noqa: F401
    _STDLIB_MODULES,
    _SYNC_IO_FUNCS,
    _SYNC_IO_MODS,
    _load_known_packages,
    ai_slop_and_cheat_guard,
)
from knowledge_portal.mcp_tools.handoff import build_handoff_pack  # noqa: F401
from knowledge_portal.mcp_tools.queries import (  # noqa: F401
    query_async_topology,
    query_contract,
    query_test_oracle,
    query_vertical_slice,
)
from knowledge_portal.mcp_tools.slicing import _STOPWORDS, _tokenize, compute_pagerank, slice_for_task  # noqa: F401
