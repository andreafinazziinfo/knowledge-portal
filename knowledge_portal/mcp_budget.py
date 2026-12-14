"""Knowledge Portal — AI-Native Token-Budget Engine, Slicer, Diff/Slop Guard & Handoff (ADR-082 Wave 1; deprecated facade).

The implementation lives in ``knowledge_portal.mcp_tools.*`` (budget_core, summary_views*, slicing, diff_guard,
diff_check, handoff, queries). Every previously importable name is still available from this module but emits a
``DeprecationWarning`` (removal in 2.0): import it from the module that owns it.
"""

from __future__ import annotations

from knowledge_portal.core.facade import install_deprecated_facade

_FORWARD: dict[str, tuple[str, ...]] = {
    "knowledge_portal.core.gitsafe": ("safe_git_paths", "safe_git_ref"),
    "knowledge_portal.mcp_tools.budget_core": (
        "_build_compact_view",
        "_filter_items",
        "_load_or_generate",
        "_truncate_to_token_cap",
        "apply_detail_budget",
        "estimate_tokens",
        "validate_args",
    ),
    "knowledge_portal.mcp_tools.diff_check": ("check_diff",),
    "knowledge_portal.mcp_tools.diff_guard": (
        "_STDLIB_MODULES",
        "_SYNC_IO_FUNCS",
        "_SYNC_IO_MODS",
        "_load_known_packages",
        "ai_slop_and_cheat_guard",
    ),
    "knowledge_portal.mcp_tools.handoff": ("build_handoff_pack",),
    "knowledge_portal.mcp_tools.queries": (
        "query_async_topology",
        "query_contract",
        "query_test_oracle",
        "query_vertical_slice",
    ),
    "knowledge_portal.mcp_tools.slicing": ("_STOPWORDS", "_tokenize", "compute_pagerank", "slice_for_task"),
    "knowledge_portal.mcp_tools.summary_views": ("build_summary_view",),
}

_ALIASES: dict[str, str] = {
    "Any": "typing:Any",
    "Counter": "collections:Counter",
    "Path": "pathlib:Path",
    "_build_summary_view": "knowledge_portal.mcp_tools.summary_views:build_summary_view",
    "ast": "ast:",
    "defaultdict": "collections:defaultdict",
    "json": "json:",
    "math": "math:",
    "re": "re:",
    "subprocess": "subprocess:",
    "sys": "sys:",
    "time": "time:",
}

install_deprecated_facade(__name__, _FORWARD, _ALIASES, public=())
