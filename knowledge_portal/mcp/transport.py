"""JSON-RPC 2.0 request handling and the stdio loop for the MCP server.

stdout is the JSON-RPC channel: nothing but one JSON document per line may be written to it. Diagnostics go
through :mod:`knowledge_portal.core.log` (stderr). Every request line gets exactly one response (except
notifications) and the loop never dies on a malformed or hostile request.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.mcp.arg_schema import check_arguments
from knowledge_portal.mcp.engine import PortalMcpEngine
from knowledge_portal.mcp.prompts import handle_prompts_get, handle_prompts_list
from knowledge_portal.mcp.protocol import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    PROTOCOL_VERSION,
    SERVER_INFO,
    RpcResponse,
    ToolResult,
    rpc_error,
    rpc_result,
)
from knowledge_portal.mcp.resources import handle_resources_list, handle_resources_read
from knowledge_portal.mcp.tool_dispatch import ARG_RULES, DISPATCH
from knowledge_portal.mcp.tools_spec import _HEAVY_DETAIL_TOOLS, CODE_MODE_TOOLS_SPEC, TOOLS_SPEC
from knowledge_portal.mcp_tools.budget_core import apply_detail_budget, validate_args

logger = get_logger(__name__)

#: The only tools reachable with ``--code-mode`` (everything else is reachable only through the sandbox SDK).
CODE_MODE_TOOL_NAMES = frozenset(spec["name"] for spec in CODE_MODE_TOOLS_SPEC)


def _tool_text_result(text: str, is_error: bool) -> ToolResult:
    """Wrap ``text`` in the MCP ``tools/call`` result envelope."""
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _tool_error(req_id: Any, payload: dict[str, Any], *, indent: int | None = None) -> RpcResponse:
    """Return an ``isError`` tool result carrying ``payload`` as JSON text."""
    return rpc_result(req_id, _tool_text_result(json.dumps(payload, indent=indent, ensure_ascii=False), True))


def _apply_budget(name: str, payload: Any, args: dict[str, Any]) -> Any:
    """Apply the ``detail`` token budget to heavy tools' payloads."""
    if name in _HEAVY_DETAIL_TOOLS and isinstance(payload, dict) and "error" not in payload:
        return apply_detail_budget(
            name,
            payload,
            detail=str(args.get("detail", "summary")),
            section=str(args.get("section", "")),
            path_prefix=str(args.get("path_prefix", "")),
            limit=int(args.get("limit", 25) or 25),
            offset=int(args.get("offset", 0) or 0),
        )
    return payload


def handle_tools_call(
    engine: PortalMcpEngine, req_id: Any, params: dict[str, Any], code_mode: bool = False
) -> RpcResponse:
    """Dispatch one ``tools/call``; argument problems become ``isError`` results, unknown tools -32601."""
    name = params.get("name", "")
    if not isinstance(name, str):
        return rpc_error(req_id, INVALID_PARAMS, "Invalid params: 'name' must be a string")
    raw_args = params.get("arguments")
    if raw_args is None:
        raw_args = {}

    fn = DISPATCH.get(name)
    if fn is None or (code_mode and name not in CODE_MODE_TOOL_NAMES):
        return rpc_error(req_id, METHOD_NOT_FOUND, f"Unknown tool: {name}")
    req_keys, allow_keys, alias_map = ARG_RULES.get(name, ((), (), {}))
    args, val_err = validate_args(name, raw_args, required=req_keys, allowed=allow_keys, aliases=alias_map)
    if val_err is not None:
        return _tool_error(req_id, val_err, indent=2)
    problems = check_arguments(name, args)
    if problems:
        return _tool_error(
            req_id,
            {"ok": False, "error": "invalid_arguments", "tool": name, "message": "; ".join(problems)},
            indent=2,
        )
    try:
        payload = fn(engine, args)
    except (ValueError, TypeError, OverflowError) as exc:
        logger.warning("tool %s rejected its arguments: %s", name, exc, exc_info=True)
        return _tool_error(req_id, {"ok": False, "error": f"Invalid arguments: {exc}"})
    payload = _apply_budget(name, payload, args)
    if isinstance(payload, dict) and "_normalized_args" in args and "_normalized_args" not in payload:
        payload = {**payload, "_normalized_args": args["_normalized_args"]}
    is_err = isinstance(payload, dict) and ("error" in payload or payload.get("ok") is False)
    return rpc_result(req_id, _tool_text_result(json.dumps(payload, indent=2, ensure_ascii=False), is_err))


def _handle_initialize(req_id: Any) -> RpcResponse:
    """Answer the ``initialize`` handshake."""
    return rpc_result(
        req_id,
        {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
            "serverInfo": SERVER_INFO,
        },
    )


def _dispatch(
    engine: PortalMcpEngine, method: str, req_id: Any, params: dict[str, Any], code_mode: bool
) -> RpcResponse:
    """Route a validated request to its handler."""
    simple: dict[str, Callable[[], RpcResponse]] = {
        "initialize": lambda: _handle_initialize(req_id),
        "ping": lambda: rpc_result(req_id, {}),
        "resources/list": lambda: handle_resources_list(req_id),
        "resources/read": lambda: handle_resources_read(engine, req_id, params),
        "prompts/list": lambda: handle_prompts_list(req_id),
        "prompts/get": lambda: handle_prompts_get(req_id, params),
        "tools/list": lambda: rpc_result(req_id, {"tools": CODE_MODE_TOOLS_SPEC if code_mode else TOOLS_SPEC}),
        "tools/call": lambda: handle_tools_call(engine, req_id, params, code_mode=code_mode),
    }
    handler = simple.get(method)
    if handler is None:
        return rpc_error(req_id, METHOD_NOT_FOUND, f"Method not found: {method}")
    return handler()


def handle_jsonrpc_request(engine: PortalMcpEngine, req: Any, code_mode: bool = False) -> RpcResponse | None:
    """Handle one decoded JSON-RPC message; always returns a response except for notifications.

    ``req`` is whatever ``json.loads`` produced, so it is validated here: non-objects, bad ids, non-string methods
    and non-object params get -32600 / -32602, and any unexpected failure inside a handler is logged and reported
    as -32603 instead of propagating.
    """
    if not isinstance(req, dict):
        return rpc_error(None, INVALID_REQUEST, "Invalid Request: expected a JSON object")
    req_id = req.get("id")
    if req_id is not None and (isinstance(req_id, bool) or not isinstance(req_id, (str, int, float))):
        return rpc_error(None, INVALID_REQUEST, "Invalid Request: 'id' must be a string, number or null")
    method = req.get("method", "")
    if not isinstance(method, str):
        return rpc_error(req_id, INVALID_REQUEST, "Invalid Request: 'method' must be a string")
    if method == "notifications/initialized" or req_id is None:
        return None
    params = req.get("params") or {}
    if not isinstance(params, dict):
        return rpc_error(req_id, INVALID_PARAMS, "Invalid params: expected an object")
    try:
        return _dispatch(engine, method, req_id, params, code_mode)
    except RecursionError:
        logger.warning("request %r nested too deeply", method)
        return rpc_error(req_id, INVALID_REQUEST, "Invalid Request: nesting too deep")
    except Exception:
        logger.exception("unhandled error while handling %r", method)
        return rpc_error(req_id, INTERNAL_ERROR, "Internal error")


def _write(resp: RpcResponse) -> bool:
    """Write one response line to stdout; return False when the client has gone away."""
    try:
        try:
            line = json.dumps(resp, ensure_ascii=False)
            sys.stdout.write(line + "\n")
        except UnicodeEncodeError:
            # lone surrogates from a hostile client cannot be encoded as UTF-8: fall back to \\u escapes
            sys.stdout.write(json.dumps(resp, ensure_ascii=True) + "\n")
        sys.stdout.flush()
    except (BrokenPipeError, ValueError):
        logger.info("stdout closed; stopping MCP loop")
        return False
    return True


def _process_line(engine: PortalMcpEngine, line: str, code_mode: bool) -> RpcResponse | None:
    """Decode and handle one input line, mapping decoding failures to JSON-RPC errors."""
    try:
        req = json.loads(line)
    except json.JSONDecodeError as exc:
        return rpc_error(None, PARSE_ERROR, str(exc))
    except RecursionError:
        return rpc_error(None, PARSE_ERROR, "Parse error: nesting too deep")
    return handle_jsonrpc_request(engine, req, code_mode=code_mode)


def _configure_stdio() -> None:
    """MCP stdio is UTF-8 with LF line ends on every platform (Windows pipes default to ANSI + CRLF)."""
    for stream, options in (
        (sys.stdin, {"encoding": "utf-8", "errors": "replace"}),  # undecodable bytes must not kill the loop
        (sys.stdout, {"encoding": "utf-8", "newline": "\n"}),
    ):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(**options)
        except (ValueError, OSError):
            logger.debug("could not reconfigure MCP stdio", exc_info=True)


def run_mcp_stdio(
    project_dir: Path, data_dir: Path, portal_url: str = "http://127.0.0.1:8000", code_mode: bool = False
) -> None:
    """Serve MCP over stdio (one JSON-RPC message per line) until stdin closes."""
    engine = PortalMcpEngine(project_dir=project_dir, data_dir=data_dir, portal_url=portal_url)
    _configure_stdio()
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        resp = _process_line(engine, line, code_mode)
        if resp is not None and not _write(resp):
            return
