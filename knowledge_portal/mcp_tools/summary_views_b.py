"""Tool-specific summary extractors, part B (slice/async/hub/contract tools)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


def _vertical_slice(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the vertical slice payload."""
    slices = data.get("slices") or []
    return {
        "_detail": "summary",
        "summary": data.get("summary") or {},
        "matched_count": len(slices),
        "top_slices": [
            {
                "id": s.get("id"),
                "feature": s.get("feature"),
                "confidence": s.get("confidence"),
                "stores": len((s.get("layers") or {}).get("stores") or []),
                "components": len((s.get("layers") or {}).get("components") or []),
                "backend": ((s.get("layers") or {}).get("backend_route") or {}).get("file"),
                "tables": (((s.get("layers") or {}).get("storage") or {}).get("db_tables") or [])[:3],
            }
            for s in slices[:6]
            if isinstance(s, dict)
        ],
        "top_stores": [
            {
                "name": st.get("name"),
                "loc": st.get("loc"),
                "god": st.get("is_god_store"),
                "api_calls": st.get("api_calls_count"),
            }
            for st in (data.get("stores") or [])[:5]
            if isinstance(st, dict)
        ],
        "_drilldown_hint": "Pass query='<feature|route|store>', layer='frontend|api|backend|storage', or detail='compact' for full 6-layer chains.",
    }


def _redis_entries(items: list[dict[str, Any]], want_lock: bool) -> list[dict[str, Any]]:
    """Reduce Redis key entries (locks or plain keys) to key, ttl and operations."""
    return [
        {
            "key": r.get("key_pattern") or r.get("key") or r.get("name"),
            "ttl": r.get("ttl"),
            "ops": (r.get("operations") or [])[:4],
        }
        for r in items
        if (str(r.get("kind", "")).lower() == "lock") == want_lock
    ]


def _async_tasks(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Build the summary view for the async tasks payload."""
    return [
        {
            "name": t.get("function") or t.get("name"),
            "queue": t.get("queue"),
            "producers": len(t.get("producers") or []),
            "retries": t.get("max_retries"),
        }
        for t in (data.get("celery_tasks") or [])[:6]
        if isinstance(t, dict)
    ]


def _async_beat(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Build the summary view for the async beat payload."""
    return [
        {"name": b.get("name"), "schedule": b.get("schedule"), "queue": b.get("queue")}
        for b in (data.get("beat_schedules") or [])[:4]
        if isinstance(b, dict)
    ]


def _async_pubsub(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Build the summary view for the async pubsub payload."""
    return [
        {"channel": c.get("channel"), "pubs": len(c.get("publishers") or []), "subs": len(c.get("subscribers") or [])}
        for c in (data.get("pubsub_channels") or [])[:5]
        if isinstance(c, dict)
    ]


def _async_streams(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Build the summary view for the async streams payload."""
    return [
        {"protocol": s.get("protocol"), "path": s.get("path"), "consumers": len(s.get("consumers") or [])}
        for s in ((data.get("ws_streams") or []) + (data.get("sse_streams") or []))[:5]
        if isinstance(s, dict)
    ]


def _async_topology(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the async topology payload."""
    kind = str(data.get("kind") or "all").lower()
    redis_items = [r for r in (data.get("redis_keys") or []) if isinstance(r, dict)]
    out_async: dict[str, Any] = {
        "_detail": "summary",
        "summary": data.get("summary") or {},
        "sample_tasks": _async_tasks(data),
        "sample_beat": _async_beat(data),
        "pubsub_channels": _async_pubsub(data),
        "streams": _async_streams(data),
        "_drilldown_hint": "Pass kind='celery'|'beat'|'redis'|'pubsub'|'ws'|'sse', query='<term>', or detail='compact' for details.",
    }
    if kind in ("all", "redis"):
        out_async["sample_redis_keys"] = _redis_entries(redis_items, False)[:8]
        out_async["sample_redis_locks"] = _redis_entries(redis_items, True)[:6]
    return out_async


def _pr_context(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the pr context payload."""
    changed = data.get("changed_files") or []
    stale_docs = data.get("stale_docs") or data.get("doc_drift") or []
    impacted_tests = data.get("impacted_tests") or []
    return {
        "_detail": "summary",
        "base": data.get("base", "main"),
        "changed_files_count": len(changed) if isinstance(changed, list) else 0,
        "sample_changed_files": changed[:12] if isinstance(changed, list) else [],
        "stale_docs_count": len(stale_docs) if isinstance(stale_docs, list) else 0,
        "sample_stale_docs": stale_docs[:6] if isinstance(stale_docs, list) else [],
        "impacted_tests_count": len(impacted_tests) if isinstance(impacted_tests, list) else 0,
        "sample_impacted_tests": impacted_tests[:8] if isinstance(impacted_tests, list) else [],
        "_drilldown_hint": "Pass detail='compact' or detail='full' for complete PR context.",
    }


def _hub_runtime(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the hub runtime payload."""
    units = data.get("units") or []
    return {
        "_detail": "summary",
        "generated_at": data.get("generated_at", ""),
        "systemd_available": data.get("systemd_available", False),
        "git_head": data.get("git_head") or {},
        "summary": data.get("summary") or {},
        "host": data.get("host") or {},
        "units_brief": [
            {"unit": u.get("unit"), "state": u.get("active_state"), "mem_mb": u.get("memory_mb")}
            for u in units[:12]
            if isinstance(u, dict)
        ],
        "_drilldown_hint": "Pass detail='compact' or detail='full' for all unit details and topology edges.",
    }


def _hub_dataops(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the hub dataops payload."""
    tsdb = data.get("timescaledb") or {}
    return {
        "_detail": "summary",
        "generated_at": data.get("generated_at", ""),
        "summary": data.get("summary") or {},
        "hypertables": [h.get("name") for h in (tsdb.get("hypertables") or [])[:12] if isinstance(h, dict)],
        "caggs": [c.get("name") for c in (tsdb.get("caggs") or [])[:12] if isinstance(c, dict)],
        "sample_feeds": [
            {"id": f.get("id"), "provider": f.get("provider")}
            for f in (data.get("feeds") or [])[:10]
            if isinstance(f, dict)
        ],
        "backup_status": (data.get("backup_321") or {}).get("pgbackrest", {}).get("status", "unknown"),
        "_drilldown_hint": "Pass detail='compact' or detail='full' for complete feeds, pipelines & 3-2-1 tiers.",
    }


def _hub_quant_factory(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the hub quant factory payload."""
    return {
        "_detail": "summary",
        "generated_at": data.get("generated_at", ""),
        "summary": data.get("summary") or {},
        "swimlane": data.get("swimlane") or [],
        "p4_frozen_seal": {
            k: (data.get("p4_frozen_seal") or {}).get(k) for k in ("status", "files_count", "total_bytes")
        },
        "sample_adapters": [
            {"name": a.get("name") or a.get("id"), "family": a.get("family")}
            for a in (data.get("adapters") or [])[:10]
            if isinstance(a, dict)
        ],
        "_drilldown_hint": "Pass detail='compact' or detail='full' for full adapter catalog & registry.",
    }


def _impact(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the impact payload."""
    d1 = data.get("d1") or data.get("direct") or []
    d2 = data.get("d2") or data.get("indirect") or []
    d3 = data.get("d3") or []
    return {
        "_detail": "summary",
        "target": data.get("target", ""),
        "matched": (data.get("matched") or [])[:5],
        "counts": {
            "d1": len(d1) if isinstance(d1, list) else 0,
            "d2": len(d2) if isinstance(d2, list) else 0,
            "d3": len(d3) if isinstance(d3, list) else 0,
            "total_impacted": data.get("total_impacted", 0),
        },
        "sample_d1": d1[:10] if isinstance(d1, list) else [],
        "sample_d2": d2[:8] if isinstance(d2, list) else [],
        "_drilldown_hint": "Pass detail='compact' or detail='full' for complete blast-radius tree.",
    }


def _search(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the search payload."""
    res_items = data.get("results") or []
    return {
        "_detail": "summary",
        "query": data.get("query", ""),
        "engine": data.get("engine", ""),
        "count": data.get("count", len(res_items) if isinstance(res_items, list) else 0),
        "results": [
            {
                "name": r.get("name") or r.get("title") or "",
                "category": r.get("category", ""),
                "path": r.get("path", ""),
            }
            for r in (res_items[:12] if isinstance(res_items, list) else [])
            if isinstance(r, dict)
        ],
        "_drilldown_hint": "Pass detail='full' for full subtitles/snippets.",
    }


def _process_flow(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the process flow payload."""
    flows = data.get("flows") or []
    return {
        "_detail": "summary",
        "query": data.get("query", ""),
        "count": data.get("count", len(flows) if isinstance(flows, list) else 0),
        "flows": [
            {
                "id": f.get("id", ""),
                "name": f.get("name") or f.get("title") or "",
                "steps_count": len(f.get("steps") or []),
                "sample_steps": (f.get("steps") or [])[:4],
            }
            for f in (flows[:8] if isinstance(flows, list) else [])
            if isinstance(f, dict)
        ],
        "_drilldown_hint": "Pass detail='full' for full process flow traces.",
    }


def _contract_schemas(data: dict[str, Any], base_out: dict[str, Any]) -> None:
    """Build the summary view for the contract schemas payload."""
    base_out["top_pydantic_models"] = [
        {"name": m.get("name"), "file": m.get("file"), "fields": m.get("field_count")}
        for m in (data.get("pydantic_models") or [])[:6]
        if isinstance(m, dict)
    ]
    base_out["top_ts_types"] = [
        {"name": t.get("name"), "file": t.get("file"), "fields": t.get("field_count")}
        for t in (data.get("ts_types") or [])[:6]
        if isinstance(t, dict)
    ]


def _contract_drift(data: dict[str, Any], base_out: dict[str, Any]) -> None:
    """Build the summary view for the contract drift payload."""
    base_out["top_drift"] = [
        {
            "pydantic": d.get("pydantic_model"),
            "ts": d.get("ts_type"),
            "missing_ts": (d.get("missing_in_ts") or [])[:4],
            "missing_py": (d.get("missing_in_py") or [])[:4],
            "mismatches": len(d.get("type_mismatches") or []),
        }
        for d in (data.get("schema_drift") or [])[:6]
        if isinstance(d, dict)
    ]
    base_out["sample_untyped_routes"] = [
        {"method": r.get("method"), "path": r.get("path"), "reason": r.get("reason")}
        for r in (data.get("untyped_routes") or [])[:5]
        if isinstance(r, dict)
    ]


def _contract_errors(data: dict[str, Any], base_out: dict[str, Any]) -> None:
    """Build the summary view for the contract errors payload."""
    err = data.get("error_taxonomy") or {}
    base_out["by_status_code"] = err.get("by_status_code") or {}
    base_out["sample_http_exceptions"] = [
        {
            "status": e.get("status_code"),
            "file": e.get("file"),
            "fn": e.get("function"),
            "detail": str(e.get("detail", ""))[:50],
        }
        for e in (err.get("http_exceptions") or [])[:6]
        if isinstance(e, dict)
    ]
    base_out["custom_exceptions"] = [
        {"name": c.get("name"), "file": c.get("file")}
        for c in (err.get("custom_exceptions") or [])[:6]
        if isinstance(c, dict)
    ]


def _contract_db_rw(data: dict[str, Any], base_out: dict[str, Any]) -> None:
    """Build the summary view for the contract db rw payload."""
    base_out["top_tables"] = [
        {
            "table": t.get("table"),
            "readers": t.get("readers_count"),
            "writers": t.get("writers_count"),
            "migrations": t.get("migrations_count"),
            "orphan": t.get("is_orphan"),
        }
        for t in (data.get("db_rw_matrix") or [])[:10]
        if isinstance(t, dict)
    ]


def _contract_proto(data: dict[str, Any], base_out: dict[str, Any]) -> None:
    """Build the summary view for the contract proto payload."""
    base_out["proto_contracts"] = [
        {
            "file": p.get("file"),
            "syntax": p.get("syntax"),
            "package": p.get("package"),
            "messages_count": p.get("messages_count", 0),
            "enums_count": p.get("enums_count", 0),
            "rpcs_count": p.get("rpcs_count", 0),
            "messages": p.get("messages") or p.get("sample_messages") or [],
            "enums": p.get("enums") or p.get("sample_enums") or [],
        }
        for p in (data.get("proto_contracts") or [])[:8]
        if isinstance(p, dict)
    ]


def _contract_runtime_modes(data: dict[str, Any], base_out: dict[str, Any]) -> None:
    """Build the summary view for the contract runtime modes payload."""
    base_out["modes"] = [
        {
            "mode": m.get("mode"),
            "risk": m.get("risk_level"),
            "detected": m.get("detected_in_code"),
            "services": (m.get("required_services") or [])[:5],
            "guards_active": m.get("active_guards_detected_count"),
            "env_vars": len(m.get("controlling_env_vars") or []),
        }
        for m in (data.get("modes") or [])[:6]
        if isinstance(m, dict)
    ]
    base_out["top_feature_flags"] = [
        {"name": f.get("name"), "default": f.get("default")}
        for f in (data.get("feature_flags") or [])[:8]
        if isinstance(f, dict)
    ]


_CONTRACT_KINDS: dict[str, Callable[[dict[str, Any], dict[str, Any]], None]] = {
    "schemas": _contract_schemas,
    "drift": _contract_drift,
    "errors": _contract_errors,
    "db_rw": _contract_db_rw,
    "proto": _contract_proto,
    "runtime_modes": _contract_runtime_modes,
}


def _contract(data: dict[str, Any]) -> dict[str, Any]:
    """Build the summary view for the contract payload."""
    kind = str(data.get("kind") or "schemas")
    base_out: dict[str, Any] = {
        "_detail": "summary",
        "kind": kind,
        "query": data.get("query", ""),
        "summary": data.get("summary") or {},
    }
    handler = _CONTRACT_KINDS.get(kind)
    if handler is not None:
        handler(data, base_out)
    base_out["_drilldown_hint"] = (
        "Pass kind='schemas'|'drift'|'errors'|'db_rw'|'runtime_modes', query='<term>', or detail='compact' for details."
    )
    return base_out


_EXTRACTORS_B: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "portal_vertical_slice": _vertical_slice,
    "portal_async_topology": _async_topology,
    "portal_pr_context": _pr_context,
    "portal_hub_runtime": _hub_runtime,
    "portal_hub_dataops": _hub_dataops,
    "portal_hub_quant_factory": _hub_quant_factory,
    "portal_impact": _impact,
    "portal_search": _search,
    "portal_process_flow": _process_flow,
    "portal_contract": _contract,
}


def summary_part_b(tool_name: str, data: dict[str, Any]) -> dict[str, Any] | None:
    """Return the summary for tools handled here, else None."""
    extractor = _EXTRACTORS_B.get(tool_name)
    return extractor(data) if extractor is not None else None
