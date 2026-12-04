"""
Knowledge Portal Zero-Dependency MCP (Model Context Protocol) Server & Query Engine.
Implements JSON-RPC 2.0 over stdio (protocolVersion 2024-11-05) using Python stdlib only.

This module is a thin facade: the implementation lives in the ``knowledge_portal.mcp`` package
(protocol, tool registry, resources, prompts, engine mixins, transport). Every name that used to
be importable from here is re-exported.
"""

from __future__ import annotations

import http as http
import json as json
import sys as sys
import urllib as urllib
from pathlib import Path as Path
from typing import Any as Any

from knowledge_portal.codemode_sandbox import CodeModeLimitError as CodeModeLimitError
from knowledge_portal.codemode_sandbox import CodeModeSecurityError as CodeModeSecurityError
from knowledge_portal.codemode_sandbox import execute_codemode as execute_codemode
from knowledge_portal.codemode_sandbox import get_codemode_sdk_reference as get_codemode_sdk_reference
from knowledge_portal.generators.arch_health import compute_arch_health as compute_arch_health
from knowledge_portal.indexer.fts_engine import FtsSearchEngine as FtsSearchEngine
from knowledge_portal.mcp.engine import PortalMcpEngine as PortalMcpEngine
from knowledge_portal.mcp.protocol import PROTOCOL_VERSION as PROTOCOL_VERSION
from knowledge_portal.mcp.protocol import SERVER_INFO as SERVER_INFO
from knowledge_portal.mcp.tools_spec import _HEAVY_DETAIL_TOOLS as _HEAVY_DETAIL_TOOLS
from knowledge_portal.mcp.tools_spec import CODE_MODE_TOOLS_SPEC as CODE_MODE_TOOLS_SPEC
from knowledge_portal.mcp.tools_spec import TOOLS_SPEC as TOOLS_SPEC
from knowledge_portal.mcp.tools_spec import _props as _props
from knowledge_portal.mcp.tools_spec import _spec as _spec
from knowledge_portal.mcp.transport import handle_jsonrpc_request as handle_jsonrpc_request
from knowledge_portal.mcp.transport import run_mcp_stdio as run_mcp_stdio
from knowledge_portal.mcp_budget import apply_detail_budget as apply_detail_budget
from knowledge_portal.mcp_budget import build_handoff_pack as build_handoff_pack
from knowledge_portal.mcp_budget import check_diff as _budget_check_diff
from knowledge_portal.mcp_budget import query_async_topology as _budget_query_async_topology
from knowledge_portal.mcp_budget import query_contract as _budget_query_contract
from knowledge_portal.mcp_budget import query_test_oracle as _budget_query_test_oracle
from knowledge_portal.mcp_budget import query_vertical_slice as _budget_query_vertical_slice
from knowledge_portal.mcp_budget import slice_for_task as _budget_slice_for_task
from knowledge_portal.mcp_budget import validate_args as validate_args
from knowledge_portal.server import MAX_FILE_BYTES as MAX_FILE_BYTES
from knowledge_portal.server import safe_resolve_text_file as safe_resolve_text_file

__all__ = [
    "CODE_MODE_TOOLS_SPEC",
    "PROTOCOL_VERSION",
    "SERVER_INFO",
    "TOOLS_SPEC",
    "_HEAVY_DETAIL_TOOLS",
    "PortalMcpEngine",
    "_budget_check_diff",
    "_budget_query_async_topology",
    "_budget_query_contract",
    "_budget_query_test_oracle",
    "_budget_query_vertical_slice",
    "_budget_slice_for_task",
    "_props",
    "_spec",
    "handle_jsonrpc_request",
    "run_mcp_stdio",
]
