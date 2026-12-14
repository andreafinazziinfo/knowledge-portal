"""MCP protocol constants, JSON-RPC error codes and response helpers."""

from __future__ import annotations

from typing import Any, TypedDict

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "knowledge-portal-mcp", "version": "1.0.0"}

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

#: JSON-RPC request ids may be strings, numbers or null (anything else is an invalid request).
RequestId = str | int | float | None


class RpcErrorBody(TypedDict):
    """The ``error`` member of a JSON-RPC 2.0 error response."""

    code: int
    message: str


class RpcResponse(TypedDict, total=False):
    """A JSON-RPC 2.0 response object (exactly one of ``result`` / ``error`` is present)."""

    jsonrpc: str
    id: Any
    result: Any
    error: RpcErrorBody


class ToolTextContent(TypedDict):
    """One text content block of a ``tools/call`` result."""

    type: str
    text: str


class ToolResult(TypedDict):
    """The ``result`` of a ``tools/call`` response."""

    content: list[ToolTextContent]
    isError: bool


def rpc_result(req_id: Any, result: Any) -> RpcResponse:
    """Build a JSON-RPC success response."""
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def rpc_error(req_id: Any, code: int, message: str) -> RpcResponse:
    """Build a JSON-RPC error response."""
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}
