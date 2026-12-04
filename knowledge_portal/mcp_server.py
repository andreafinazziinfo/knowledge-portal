"""
Knowledge Portal Zero-Dependency MCP (Model Context Protocol) Server & Query Engine.
Implements JSON-RPC 2.0 over stdio (protocolVersion 2024-11-05) using Python stdlib only.

This module is a thin facade: the implementation lives in the ``knowledge_portal.mcp`` package
(protocol, tool registry, resources, prompts, engine mixins, transport). Every name that used to
be importable from here is re-exported.
"""

from __future__ import annotations

import http  # noqa: F401  (re-export: historical module attribute)
import json  # noqa: F401
import sys  # noqa: F401
import urllib  # noqa: F401
from pathlib import Path  # noqa: F401
from typing import Any  # noqa: F401

from knowledge_portal.codemode_sandbox import (  # noqa: F401
    CodeModeLimitError,
    CodeModeSecurityError,
    execute_codemode,
    get_codemode_sdk_reference,
)
from knowledge_portal.generators.arch_health import compute_arch_health  # noqa: F401
from knowledge_portal.indexer.fts_engine import FtsSearchEngine  # noqa: F401
from knowledge_portal.mcp.engine import PortalMcpEngine
from knowledge_portal.mcp.protocol import PROTOCOL_VERSION, SERVER_INFO
from knowledge_portal.mcp.tools_spec import (
    _HEAVY_DETAIL_TOOLS,
    CODE_MODE_TOOLS_SPEC,
    TOOLS_SPEC,
    _props,
    _spec,
)
from knowledge_portal.mcp.transport import handle_jsonrpc_request, run_mcp_stdio
from knowledge_portal.mcp_budget import (  # noqa: F401
    apply_detail_budget,
    build_handoff_pack,
    validate_args,
)
from knowledge_portal.mcp_budget import check_diff as _budget_check_diff  # noqa: F401
from knowledge_portal.mcp_budget import query_async_topology as _budget_query_async_topology  # noqa: F401
from knowledge_portal.mcp_budget import query_contract as _budget_query_contract  # noqa: F401
from knowledge_portal.mcp_budget import query_test_oracle as _budget_query_test_oracle  # noqa: F401
from knowledge_portal.mcp_budget import query_vertical_slice as _budget_query_vertical_slice  # noqa: F401
from knowledge_portal.mcp_budget import slice_for_task as _budget_slice_for_task  # noqa: F401
from knowledge_portal.server import MAX_FILE_BYTES, safe_resolve_text_file  # noqa: F401

__all__ = [
    "CODE_MODE_TOOLS_SPEC",
    "PROTOCOL_VERSION",
    "SERVER_INFO",
    "TOOLS_SPEC",
    "PortalMcpEngine",
    "_HEAVY_DETAIL_TOOLS",
    "_props",
    "_spec",
    "handle_jsonrpc_request",
    "run_mcp_stdio",
]
