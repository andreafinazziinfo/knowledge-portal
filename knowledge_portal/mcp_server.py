"""Knowledge Portal Zero-Dependency MCP (Model Context Protocol) Server & Query Engine (deprecated facade).

Implements JSON-RPC 2.0 over stdio (protocolVersion 2024-11-05) using Python stdlib only. The implementation lives
in the :mod:`knowledge_portal.mcp` package. Stable public API of this module (never deprecated):
:class:`PortalMcpEngine` and :func:`run_mcp_stdio`. Every other historical name is still importable but emits a
``DeprecationWarning`` (removal in 2.0): import it from the ``knowledge_portal.mcp.*`` module that owns it.
"""

from __future__ import annotations

from knowledge_portal.core.facade import install_deprecated_facade
from knowledge_portal.mcp.engine import PortalMcpEngine as PortalMcpEngine
from knowledge_portal.mcp.transport import run_mcp_stdio as run_mcp_stdio

_FORWARD: dict[str, tuple[str, ...]] = {
    "knowledge_portal.codemode.errors": ("CodeModeLimitError", "CodeModeSecurityError"),
    "knowledge_portal.codemode.isolation": ("execute_codemode",),
    "knowledge_portal.codemode.sdk_reference": ("get_codemode_sdk_reference",),
    "knowledge_portal.generators.arch_health": ("compute_arch_health",),
    "knowledge_portal.http.security": ("MAX_FILE_BYTES", "safe_resolve_text_file"),
    "knowledge_portal.indexer.fts_engine": ("FtsSearchEngine",),
    "knowledge_portal.mcp.protocol": ("PROTOCOL_VERSION", "SERVER_INFO"),
    "knowledge_portal.mcp.tools_spec": ("CODE_MODE_TOOLS_SPEC", "TOOLS_SPEC", "_HEAVY_DETAIL_TOOLS", "_props", "_spec"),
    "knowledge_portal.mcp.transport": ("handle_jsonrpc_request",),
    "knowledge_portal.mcp_tools.budget_core": ("apply_detail_budget", "validate_args"),
    "knowledge_portal.mcp_tools.handoff": ("build_handoff_pack",),
}

_ALIASES: dict[str, str] = {
    "Any": "typing:Any",
    "Path": "pathlib:Path",
    "_budget_check_diff": "knowledge_portal.mcp_tools.diff_check:check_diff",
    "_budget_query_async_topology": "knowledge_portal.mcp_tools.queries:query_async_topology",
    "_budget_query_contract": "knowledge_portal.mcp_tools.queries:query_contract",
    "_budget_query_test_oracle": "knowledge_portal.mcp_tools.queries:query_test_oracle",
    "_budget_query_vertical_slice": "knowledge_portal.mcp_tools.queries:query_vertical_slice",
    "_budget_slice_for_task": "knowledge_portal.mcp_tools.slicing:slice_for_task",
    "http": "http:",
    "json": "json:",
    "sys": "sys:",
    "urllib": "urllib:",
}

install_deprecated_facade(__name__, _FORWARD, _ALIASES, public=("PortalMcpEngine", "run_mcp_stdio"))
