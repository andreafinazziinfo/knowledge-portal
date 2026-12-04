"""JSON-RPC 2.0 request handling and the stdio loop for the MCP server."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from knowledge_portal.mcp.engine import PortalMcpEngine
from knowledge_portal.mcp.prompts import handle_prompts_get, handle_prompts_list
from knowledge_portal.mcp.protocol import PROTOCOL_VERSION, SERVER_INFO, rpc_error, rpc_result
from knowledge_portal.mcp.resources import handle_resources_list, handle_resources_read
from knowledge_portal.mcp.tool_dispatch import ARG_RULES, DISPATCH
from knowledge_portal.mcp.tools_spec import _HEAVY_DETAIL_TOOLS, CODE_MODE_TOOLS_SPEC, TOOLS_SPEC
from knowledge_portal.mcp_budget import apply_detail_budget, validate_args


def _tool_text_result(text: str, is_error: bool) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _apply_budget(name: str, payload: Any, args: dict[str, Any]) -> Any:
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


def handle_tools_call(engine: PortalMcpEngine, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
    name = params.get("name", "")
    raw_args = params.get("arguments")
    if raw_args is None:
        raw_args = {}

    fn = DISPATCH.get(name)
    if fn is None:
        return rpc_error(req_id, -32601, f"Unknown tool: {name}")
    req_keys, allow_keys, alias_map = ARG_RULES.get(name, ((), (), {}))
    args, val_err = validate_args(name, raw_args, required=req_keys, allowed=allow_keys, aliases=alias_map)
    if val_err is not None:
        return rpc_result(req_id, _tool_text_result(json.dumps(val_err, indent=2, ensure_ascii=False), True))
    try:
        payload = fn(engine, args)
    except (ValueError, TypeError, OverflowError) as exc:
        text = json.dumps({"ok": False, "error": f"Invalid arguments: {exc}"})
        return rpc_result(req_id, _tool_text_result(text, True))
    payload = _apply_budget(name, payload, args)
    if isinstance(payload, dict) and "_normalized_args" in args and "_normalized_args" not in payload:
        payload = {**payload, "_normalized_args": args["_normalized_args"]}
    is_err = isinstance(payload, dict) and ("error" in payload or payload.get("ok") is False)
    return rpc_result(req_id, _tool_text_result(json.dumps(payload, indent=2, ensure_ascii=False), is_err))


def _handle_initialize(req_id: Any) -> dict[str, Any]:
    return rpc_result(
        req_id,
        {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
            "serverInfo": SERVER_INFO,
        },
    )


def handle_jsonrpc_request(
    engine: PortalMcpEngine, req: dict[str, Any], code_mode: bool = False
) -> dict[str, Any] | None:
    method = req.get("method", "")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return None

    simple: dict[str, Callable[[], dict[str, Any]]] = {
        "initialize": lambda: _handle_initialize(req_id),
        "ping": lambda: rpc_result(req_id, {}),
        "resources/list": lambda: handle_resources_list(req_id),
        "resources/read": lambda: handle_resources_read(engine, req_id, params),
        "prompts/list": lambda: handle_prompts_list(req_id),
        "prompts/get": lambda: handle_prompts_get(req_id, params),
        "tools/list": lambda: rpc_result(req_id, {"tools": CODE_MODE_TOOLS_SPEC if code_mode else TOOLS_SPEC}),
        "tools/call": lambda: handle_tools_call(engine, req_id, params),
    }
    handler = simple.get(method)
    if handler is None:
        return rpc_error(req_id, -32601, f"Method not found: {method}")
    return handler()


def run_mcp_stdio(
    project_dir: Path, data_dir: Path, portal_url: str = "http://127.0.0.1:8000", code_mode: bool = False
) -> None:
    engine = PortalMcpEngine(project_dir=project_dir, data_dir=data_dir, portal_url=portal_url)
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            err_resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()
            continue
        resp = handle_jsonrpc_request(engine, req, code_mode=code_mode)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
