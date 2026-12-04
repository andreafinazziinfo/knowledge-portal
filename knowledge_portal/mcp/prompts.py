"""MCP prompts: catalogue and renderers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from knowledge_portal.mcp.protocol import rpc_error, rpc_result

PROMPTS: list[dict[str, Any]] = [
    {
        "name": "audit_pr_impact",
        "description": "Analyze blast radius, cycles, and OWASP/SRE findings for a target module.",
        "arguments": [{"name": "target", "required": True}],
    },
    {
        "name": "onboard_module",
        "description": "Generate an onboarding briefing for a module using context-pack and API catalog.",
        "arguments": [{"name": "module", "required": True}],
    },
]


def _audit_pr_impact(pargs: dict[str, Any]) -> str:
    tgt = str(pargs.get("target", "main"))
    return f"Run portal_impact('{tgt}'), portal_health_audit(), and portal_arch_diff() to assess blast radius and regression risk before merging."


def _onboard_module(pargs: dict[str, Any]) -> str:
    mod = str(pargs.get("module", "core"))
    return f"Use portal_context_pack('{mod}') and portal_api_catalog('{mod}') to summarize architecture, dependencies, and public routes."


_RENDERERS: dict[str, Callable[[dict[str, Any]], str]] = {
    "audit_pr_impact": _audit_pr_impact,
    "onboard_module": _onboard_module,
}


def handle_prompts_list(req_id: Any) -> dict[str, Any]:
    return rpc_result(req_id, {"prompts": PROMPTS})


def handle_prompts_get(req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
    pname = str(params.get("name", ""))
    pargs = params.get("arguments") or {}
    render = _RENDERERS.get(pname)
    if render is None:
        return rpc_error(req_id, -32602, f"Unknown prompt: {pname}")
    text = render(pargs)
    return rpc_result(req_id, {"messages": [{"role": "user", "content": {"type": "text", "text": text}}]})
