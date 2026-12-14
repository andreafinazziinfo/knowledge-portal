"""Typed SDK reference served by ``portal_discover``."""

from __future__ import annotations

from typing import Any


def get_codemode_sdk_reference(topic: str = "") -> dict[str, Any]:
    """Return typed SDK reference for `portal_discover` (~1k token footprint)."""
    methods = [
        {
            "call": "portal.search(query, limit=15)",
            "returns": "{query, engine, count, results: [{name, category, path, tab, subtitle}]}",
        },
        {"call": "portal.neighbors(node_id, depth=1)", "returns": "{query, depth, matched_nodes, neighbors, edges}"},
        {
            "call": "portal.impact(target, max_depth=3)",
            "returns": "{target, risk, counts: {d1, d2, d3, total}, by_depth, affected_flows}",
        },
        {"call": "portal.flows(query='', limit=10)", "returns": "{query, count, flows}"},
        {"call": "portal.schema(table='')", "returns": "{table, count, tables}"},
        {"call": "portal.stack()", "returns": "Technology stack inventory dict"},
        {
            "call": "portal.health()",
            "returns": "{summary: {health_score, grade, cycle_count, orphan_count, ...}, cycles, orphans, god_files, layer_violations}",
        },
        {
            "call": "portal.api_catalog(query='')",
            "returns": "{summary, tags, endpoints: [{method, path, tag, handler, file, line, auth, response_model}]}",
        },
        {
            "call": "portal.arch_diff()",
            "returns": "{has_previous_snapshot, summary: {score_delta, cycle_delta, added_modules, ...}, history}",
        },
        {
            "call": "portal.call_graph(symbol='', max_depth=3)",
            "returns": "{summary, chains} or {query, count, matches: [{id, signature, callers, callees, db_tables}]}",
        },
        {
            "call": "portal.ownership()",
            "returns": "{codeowners_file, domains: [{domain, bus_factor, codeowners, conway_status}]}",
        },
        {"call": "portal.invariants()", "returns": "{rules_file, builtin_invariants: [{id, severity, rule}]}"},
        {"call": "portal.validate_change(paths)", "returns": "{allowed, violations, warnings}"},
        {
            "call": "portal.mission_pack(task, max_tokens=6000)",
            "returns": "{task, target_files, estimated_tokens, validation, markdown}",
        },
        {"call": "portal.pr_context(base='main')", "returns": "{stale_docs, impacted_tests, pr_comment_markdown}"},
        {"call": "portal.telemetry()", "returns": "Live host & portal sync telemetry dict"},
        {"call": "portal.context_pack(topic, max_tokens=4000)", "returns": "{topic, estimated_tokens, markdown}"},
        {"call": "portal.read_doc(path, max_chars=8000)", "returns": "{path, content, truncated}"},
        {
            "call": "portal.git_dag(refresh=False)",
            "returns": "{default_branch, summary, worktrees, open_prs, stacked_chains, merge_order, workflows}",
        },
        {
            "call": "portal.adr_graph(domain='', status='')",
            "returns": "{total_adrs, by_status, by_domain, nodes, edges, runbooks}",
        },
        {
            "call": "portal.mission_control(refresh=False)",
            "returns": "{kpis, subsystems, anomalies, quick_jumps, hub_extension}",
        },
    ]
    q = (topic or "").strip().lower()
    if q:
        filtered = [m for m in methods if q in m["call"].lower() or q in m["returns"].lower()]
        if filtered:
            methods = filtered
    return {
        "mode": "cloudflare-style-codemode-readonly",
        "usage": "Write a short Python snippet using `portal.<method>(...)` and assign the final value to `result` (or end with an expression). Imports, I/O, and private attributes are blocked.",
        "builtins": [
            "len",
            "sorted",
            "min",
            "max",
            "sum",
            "any",
            "all",
            "list",
            "dict",
            "set",
            "tuple",
            "str",
            "int",
            "float",
            "bool",
            "round",
            "enumerate",
            "zip",
            "range",
        ],
        "methods": methods,
    }
