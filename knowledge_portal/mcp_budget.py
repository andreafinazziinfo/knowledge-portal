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

import ast as ast
import json as json
import math as math
import re as re
import subprocess as subprocess  # shared module object: patches via this facade reach all callers
import sys as sys
import time as time
from collections import Counter as Counter
from collections import defaultdict as defaultdict
from pathlib import Path as Path
from typing import Any as Any

from knowledge_portal.core.gitsafe import safe_git_paths as safe_git_paths
from knowledge_portal.core.gitsafe import safe_git_ref as safe_git_ref
from knowledge_portal.mcp_tools.budget_core import _build_compact_view as _build_compact_view
from knowledge_portal.mcp_tools.budget_core import _filter_items as _filter_items
from knowledge_portal.mcp_tools.budget_core import _load_or_generate as _load_or_generate
from knowledge_portal.mcp_tools.budget_core import _truncate_to_token_cap as _truncate_to_token_cap
from knowledge_portal.mcp_tools.budget_core import apply_detail_budget as apply_detail_budget
from knowledge_portal.mcp_tools.budget_core import estimate_tokens as estimate_tokens
from knowledge_portal.mcp_tools.budget_core import validate_args as validate_args
from knowledge_portal.mcp_tools.diff_check import check_diff as check_diff
from knowledge_portal.mcp_tools.diff_guard import _STDLIB_MODULES as _STDLIB_MODULES
from knowledge_portal.mcp_tools.diff_guard import _SYNC_IO_FUNCS as _SYNC_IO_FUNCS
from knowledge_portal.mcp_tools.diff_guard import _SYNC_IO_MODS as _SYNC_IO_MODS
from knowledge_portal.mcp_tools.diff_guard import _load_known_packages as _load_known_packages
from knowledge_portal.mcp_tools.diff_guard import ai_slop_and_cheat_guard as ai_slop_and_cheat_guard
from knowledge_portal.mcp_tools.handoff import build_handoff_pack as build_handoff_pack
from knowledge_portal.mcp_tools.queries import query_async_topology as query_async_topology
from knowledge_portal.mcp_tools.queries import query_contract as query_contract
from knowledge_portal.mcp_tools.queries import query_test_oracle as query_test_oracle
from knowledge_portal.mcp_tools.queries import query_vertical_slice as query_vertical_slice
from knowledge_portal.mcp_tools.slicing import _STOPWORDS as _STOPWORDS
from knowledge_portal.mcp_tools.slicing import _tokenize as _tokenize
from knowledge_portal.mcp_tools.slicing import compute_pagerank as compute_pagerank
from knowledge_portal.mcp_tools.slicing import slice_for_task as slice_for_task
from knowledge_portal.mcp_tools.summary_views import build_summary_view as build_summary_view

_build_summary_view = build_summary_view  # historical private alias
