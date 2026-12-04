"""Per-tool argument rules (validation/aliases) and the engine dispatch table."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

ArgRule = tuple[tuple[str, ...], tuple[str, ...], dict[str, str]]

ARG_RULES: dict[str, ArgRule] = {
    "portal_search": (("query",), ("query", "limit"), {"q": "query", "topic": "query", "task": "query"}),
    "portal_process_flow": ((), ("query", "limit"), {"q": "query", "topic": "query"}),
    "portal_db_schema": ((), ("table",), {"query": "table", "name": "table"}),
    "portal_stack": ((), ("query",), {"q": "query", "package": "query"}),
    "portal_telemetry": ((), ("url",), {}),
    "portal_read_doc": (("path",), ("path",), {"file": "path", "rel_path": "path"}),
    "portal_graph_neighbors": (("node_id",), ("node_id", "depth"), {"node": "node_id", "target": "node_id"}),
    "portal_context_pack": (("topic",), ("topic", "max_tokens"), {"query": "topic", "task": "topic", "q": "topic"}),
    "portal_impact": (
        ("target",),
        ("target", "max_depth"),
        {"path": "target", "symbol": "target", "node_id": "target"},
    ),
    "portal_health_audit": ((), (), {}),
    "portal_api_catalog": ((), ("query",), {"q": "query", "route": "query"}),
    "portal_arch_diff": ((), (), {}),
    "portal_call_chain": ((), ("symbol", "max_depth"), {"query": "symbol", "target": "symbol"}),
    "portal_mission_pack": (("task",), ("task", "max_tokens"), {"query": "task", "topic": "task", "q": "task"}),
    "portal_validate_change": (("paths",), ("paths",), {"files": "paths"}),
    "portal_pr_context": ((), ("base",), {}),
    "portal_config_matrix": ((), ("drift_only",), {}),
    "portal_iac_topology": ((), (), {}),
    "portal_ai_registry": ((), (), {}),
    "portal_compliance": ((), ("framework",), {}),
    "portal_cve_report": ((), (), {}),
    "portal_dead_code": ((), (), {}),
    "portal_deep_audit": ((), (), {}),
    "portal_git_dag": ((), ("refresh",), {}),
    "portal_adr_graph": ((), ("domain", "status"), {}),
    "portal_mission_control": ((), ("refresh",), {}),
    "portal_discover": ((), ("topic",), {"query": "topic"}),
    "portal_codemode": (("code",), ("code",), {}),
    "portal_slice_for_task": (
        ("task",),
        ("task", "max_tokens", "focus_paths"),
        {"query": "task", "topic": "task", "q": "task"},
    ),
    "portal_check_diff": ((), ("files", "base", "max_tokens"), {"paths": "files"}),
    "portal_agent_instructions_audit": ((), ("detail",), {}),
    "portal_handoff_pack": ((), ("task", "files", "max_tokens"), {"query": "task", "topic": "task", "paths": "files"}),
    "portal_test_oracle": ((), ("files", "symbols", "max_tests", "include_slow"), {"paths": "files"}),
    "portal_sarif_findings": ((), ("tool", "severity", "detail"), {}),
    "portal_vertical_slice": ((), ("query", "layer", "detail"), {"q": "query", "route": "query", "feature": "query"}),
    "portal_async_topology": ((), ("kind", "query", "detail"), {"q": "query", "type": "kind"}),
    "portal_contract": ((), ("kind", "query", "detail"), {"q": "query", "type": "kind"}),
}

DISPATCH: dict[str, Callable[[Any, dict[str, Any]], Any]] = {
    "portal_search": lambda e, a: e.search(a.get("query", ""), a.get("limit", 15)),
    "portal_process_flow": lambda e, a: e.process_flow(a.get("query", ""), a.get("limit", 10)),
    "portal_db_schema": lambda e, a: e.db_schema(a.get("table", "")),
    "portal_stack": lambda e, a: e.stack(a.get("query", "")),
    "portal_telemetry": lambda e, a: e.telemetry(a.get("url", "")),
    "portal_read_doc": lambda e, a: e.read_doc(a.get("path", "")),
    "portal_graph_neighbors": lambda e, a: e.graph_neighbors(a.get("node_id", ""), a.get("depth", 1)),
    "portal_context_pack": lambda e, a: e.context_pack(a.get("topic", ""), a.get("max_tokens", 4000)),
    "portal_impact": lambda e, a: e.impact(a.get("target", ""), a.get("max_depth", 3)),
    "portal_health_audit": lambda e, _a: e.health_audit(),
    "portal_api_catalog": lambda e, a: e.api_catalog(a.get("query", "")),
    "portal_arch_diff": lambda e, _a: e.arch_diff(),
    "portal_call_chain": lambda e, a: e.call_graph(a.get("symbol", ""), a.get("max_depth", 3)),
    "portal_mission_pack": lambda e, a: e.mission_pack(a.get("task", ""), a.get("max_tokens", 6000)),
    "portal_validate_change": lambda e, a: e.validate_change(a.get("paths") or []),
    "portal_pr_context": lambda e, a: e.pr_context(a.get("base", "main")),
    "portal_config_matrix": lambda e, a: e.config_matrix(bool(a.get("drift_only", False))),
    "portal_iac_topology": lambda e, _a: e.iac_topology(),
    "portal_ai_registry": lambda e, _a: e.ai_registry(),
    "portal_compliance": lambda e, a: e.compliance_posture(a.get("framework", "all")),
    "portal_cve_report": lambda e, _a: e.cve_report(),
    "portal_dead_code": lambda e, _a: e.dead_code(),
    "portal_deep_audit": lambda e, _a: e.deep_audit(),
    "portal_git_dag": lambda e, a: e.git_dag(refresh=bool(a.get("refresh", False))),
    "portal_adr_graph": lambda e, a: e.adr_graph(domain=a.get("domain", ""), status=a.get("status", "")),
    "portal_mission_control": lambda e, a: e.mission_control(refresh=bool(a.get("refresh", False))),
    "portal_discover": lambda e, a: e.codemode_discover(a.get("topic", "")),
    "portal_codemode": lambda e, a: e.codemode_execute(a.get("code", "")),
    "portal_slice_for_task": lambda e, a: e.slice_for_task(
        a.get("task", ""), int(a.get("max_tokens", 2000) or 2000), a.get("focus_paths") or []
    ),
    "portal_check_diff": lambda e, a: e.check_diff(
        a.get("files") or [], a.get("base", "HEAD"), int(a.get("max_tokens", 1500) or 1500)
    ),
    "portal_agent_instructions_audit": lambda e, a: e.agent_instructions_audit(detail=a.get("detail", "summary")),
    "portal_handoff_pack": lambda e, a: e.handoff_pack(
        a.get("task", ""), a.get("files") or [], int(a.get("max_tokens", 1500) or 1500)
    ),
    "portal_test_oracle": lambda e, a: e.test_oracle(
        a.get("files") or [],
        a.get("symbols") or [],
        int(a.get("max_tests", 8) or 8),
        bool(a.get("include_slow", False)),
    ),
    "portal_sarif_findings": lambda e, a: e.sarif_findings(
        a.get("tool", ""), a.get("severity", ""), a.get("detail", "summary")
    ),
    "portal_vertical_slice": lambda e, a: e.vertical_slice(
        a.get("query", ""), a.get("layer", "all"), a.get("detail", "summary")
    ),
    "portal_async_topology": lambda e, a: e.async_topology(
        a.get("kind", "all"), a.get("query", ""), a.get("detail", "summary")
    ),
    "portal_contract": lambda e, a: e.contract(
        a.get("kind", "schemas"), a.get("query", ""), a.get("detail", "summary")
    ),
}
