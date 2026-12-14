"""Query helpers: test oracle, vertical slice, async topology, contracts."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from knowledge_portal.mcp_tools.budget_core import _load_or_generate, _truncate_to_token_cap, apply_detail_budget


def _select_tests_for_files(
    files: list[str] | None, s2t: dict[str, list[dict[str, Any]]], include_slow: bool
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Map changed source files to tests; return ``(selected tests by path, files with no mapped test)``."""
    selected: dict[str, dict[str, Any]] = {}
    blind_spots: list[str] = []
    for raw_f in files or []:
        f = str(raw_f).replace("\\", "/").lstrip("./")
        if not f:
            continue
        matches = s2t.get(f)
        if not matches:
            # suffix match
            for k, v in s2t.items():
                if k.endswith(f) or f.endswith(k):
                    matches = v
                    break
        if not matches:
            blind_spots.append(f)
            continue
        for m in matches:
            if not include_slow and str(m.get("tier", "fast")) == "slow":
                continue
            tpath = str(m.get("test", ""))
            if tpath and tpath not in selected:
                selected[tpath] = m
    return selected, blind_spots


def _select_tests_for_symbols(
    symbols: list[str] | None,
    sym2t: dict[str, list[str]],
    tests_meta: dict[str, dict[str, Any]],
    include_slow: bool,
    selected: dict[str, dict[str, Any]],
) -> None:
    """Add tests that exercise the given symbols to ``selected`` (in place)."""
    for sym in symbols or []:
        name = str(sym).strip()
        if not name:
            continue
        for tpath in sym2t.get(name) or []:
            meta = tests_meta.get(tpath) or {}
            tier = str(meta.get("tier", "fast"))
            if not include_slow and tier == "slow":
                continue
            if tpath not in selected:
                selected[tpath] = {
                    "test": tpath,
                    "confidence": "symbol_patch",
                    "tier": tier,
                    "runtime_ms": meta.get("runtime_ms", 200),
                    "fixtures": (meta.get("fixtures") or [])[:4],
                }


def _test_command(ordered: list[dict[str, Any]]) -> str:
    """Build the ready-to-run pytest / vitest command line for the selected tests."""
    py_tests = [str(x["test"]) for x in ordered if str(x.get("test", "")).endswith(".py")]
    js_tests = [str(x["test"]) for x in ordered if not str(x.get("test", "")).endswith(".py")]
    cmds: list[str] = []
    if py_tests:
        cmds.append("pytest -q " + " ".join(py_tests))
    if js_tests:
        cmds.append("npx vitest run " + " ".join(js_tests))
    return " && ".join(cmds)


def query_test_oracle(
    engine: Any,
    files: list[str] | None = None,
    symbols: list[str] | None = None,
    max_tests: int = 8,
    include_slow: bool = False,
    test_oracle_gen: Any = None,
) -> dict[str, Any]:
    """Select 3-8 fastest pertinent tests and ready-to-run command in <= 500 tokens."""
    cap = max(1, min(int(max_tests or 8), 15))
    oracle = (
        _load_or_generate(engine, "test-oracle.json", test_oracle_gen)
        if test_oracle_gen
        else (engine._load_json("test-oracle.json") or {})
    )
    s2t: dict[str, list[dict[str, Any]]] = oracle.get("source_to_tests") or {}
    sym2t: dict[str, list[str]] = oracle.get("symbol_to_tests") or {}
    raw_tests_meta = oracle.get("tests")
    tests_meta: dict[str, dict[str, Any]] = raw_tests_meta if isinstance(raw_tests_meta, dict) else {}

    selected, blind_spots = _select_tests_for_files(files, s2t, include_slow)
    _select_tests_for_symbols(symbols, sym2t, tests_meta, include_slow, selected)

    ordered = sorted(
        selected.values(),
        key=lambda x: (
            {"fast": 0, "medium": 1, "slow": 2}.get(str(x.get("tier", "fast")), 9),
            int(x.get("runtime_ms", 200)),
            str(x.get("test", "")),
        ),
    )[:cap]
    fixtures = sorted({fx for x in ordered for fx in (x.get("fixtures") or [])})[:8]

    return _truncate_to_token_cap(
        {
            "summary": oracle.get("summary") or {},
            "matched_count": len(ordered),
            "tests": ordered,
            "command": _test_command(ordered),
            "fixtures_required": fixtures,
            "blind_spot": bool(blind_spots and not ordered),
            "blind_spot_files": blind_spots[:8],
        },
        cap=500,
    )


# ── Vertical Slice & Async Topology Query Helpers (Wave 2) ──────────────────


def _slice_blob(s: dict[str, Any]) -> str:
    """Lower-cased searchable text of one vertical slice."""
    layers = s.get("layers") or {}
    return " ".join(
        [
            str(s.get("id", "")),
            str(s.get("feature", "")),
            str(s.get("endpoint", "")),
            " ".join(str(x) for x in (layers.get("components") or [])),
            " ".join(str(x) for x in (layers.get("stores") or [])),
            " ".join(str(x) for x in (layers.get("api_clients") or [])),
            str((layers.get("backend_route") or {}).get("file", "")),
            str((layers.get("backend_route") or {}).get("handler", "")),
            " ".join(str(x) for x in ((layers.get("services_and_tasks") or {}).get("celery_tasks") or [])),
            " ".join(str(x) for x in ((layers.get("storage") or {}).get("db_tables") or [])),
        ]
    ).lower()


_LAYER_KEYS: dict[str, tuple[str, ...]] = {
    "frontend": ("components", "stores", "api_clients"),
    "api": ("api_clients", "backend_route"),
    "backend": ("backend_route", "services_and_tasks"),
    "storage": ("storage",),
}


def _project_layer(s: dict[str, Any], lyr: str) -> dict[str, Any]:
    """Return slice ``s`` restricted to the requested layer group."""
    layers = s.get("layers") or {}
    keys = _LAYER_KEYS.get(lyr)
    sub = {k: layers.get(k) for k in keys} if keys else layers
    return {**s, "layers": sub}


def query_vertical_slice(
    engine: Any,
    query: str = "",
    layer: str = "all",
    detail: str = "summary",
    vertical_slices_gen: Any = None,
) -> dict[str, Any]:
    """Query cross-stack 6-layer vertical slices with strict detail budget."""
    data = (
        _load_or_generate(engine, "vertical-slices.json", vertical_slices_gen)
        if vertical_slices_gen
        else (engine._load_json("vertical-slices.json") or {})
    )
    if not isinstance(data, dict):
        data = {}

    q = (query or "").strip().lower()
    lyr = (layer or "all").strip().lower()
    allowed_layers = ("all", "frontend", "api", "backend", "storage")
    if lyr not in allowed_layers:
        return {
            "ok": False,
            "error": "invalid_layer",
            "layer": layer,
            "allowed": list(allowed_layers),
        }
    slices = list(data.get("slices") or [])
    stores = list(data.get("stores") or [])

    if q:
        slices = [s for s in slices if isinstance(s, dict) and q in _slice_blob(s)]
        stores = [
            st
            for st in stores
            if isinstance(st, dict) and q in f"{st.get('name', '')} {st.get('id', '')} {st.get('file', '')}".lower()
        ]
    if lyr != "all":
        slices = [_project_layer(s, lyr) for s in slices]

    scoped = {**data, "slices": slices, "stores": stores, "query": query, "layer": lyr}
    res = apply_detail_budget("portal_vertical_slice", scoped, detail=detail)
    if (detail or "summary").strip().lower() == "summary":
        res = _truncate_to_token_cap(res, cap=800)
    return res


_ASYNC_SECTIONS = {
    "celery": "celery_tasks",
    "beat": "beat_schedules",
    "redis": "redis_keys",
    "pubsub": "pubsub_channels",
    "ws": "ws_streams",
    "sse": "sse_streams",
}


def query_async_topology(
    engine: Any,
    kind: str = "all",
    query: str = "",
    detail: str = "summary",
    async_topology_gen: Any = None,
) -> dict[str, Any]:
    """Query Celery tasks, Beat schedules, Redis keys/locks, Pub/Sub & WS/SSE topology."""
    data = (
        _load_or_generate(engine, "async-topology.json", async_topology_gen)
        if async_topology_gen
        else (engine._load_json("async-topology.json") or {})
    )
    if not isinstance(data, dict):
        data = {}

    k = (kind or "all").strip().lower()
    allowed_kinds = ("all", "celery", "beat", "redis", "pubsub", "ws", "sse")
    if k not in allowed_kinds:
        return {
            "ok": False,
            "error": "invalid_kind",
            "kind": kind,
            "allowed": list(allowed_kinds),
        }
    q = (query or "").strip().lower()

    def _matches(item: Any) -> bool:
        """True when the item's JSON mentions the query (always True without a query)."""
        return not q or q in json.dumps(item, ensure_ascii=False).lower()

    scoped: dict[str, Any] = {
        "schema_version": data.get("schema_version", "1.0"),
        "generated_at": data.get("generated_at", ""),
        "summary": data.get("summary") or {},
        "kind": k,
        "query": query,
    }
    for key in [_ASYNC_SECTIONS[k]] if k in _ASYNC_SECTIONS else list(_ASYNC_SECTIONS.values()):
        scoped[key] = [x for x in (data.get(key) or []) if _matches(x)]
    if k not in _ASYNC_SECTIONS and (detail or "summary").strip().lower() == "full":
        scoped["graph"] = data.get("graph") or {"nodes": [], "edges": []}
        scoped["frontend_consumers"] = data.get("frontend_consumers") or {}

    res = apply_detail_budget("portal_async_topology", scoped, detail=detail)
    if (detail or "summary").strip().lower() == "summary":
        res = _truncate_to_token_cap(res, cap=700)
    return res


_Matcher = Callable[[Any], bool]


def _filter(items: Any, matches: _Matcher) -> list[Any]:
    """Keep the items accepted by ``matches`` (None-safe)."""
    return [x for x in (items or []) if matches(x)]


def _contract_schemas(data: dict[str, Any], scoped: dict[str, Any], matches: _Matcher, q: str) -> None:
    """Scope the Pydantic / TypeScript schema lists."""
    scoped["pydantic_models"] = _filter(data.get("pydantic_models"), matches)
    scoped["ts_types"] = _filter(data.get("ts_types"), matches)
    scoped["matched_schemas"] = _filter(data.get("matched_schemas"), matches)


def _contract_drift(data: dict[str, Any], scoped: dict[str, Any], matches: _Matcher, q: str) -> None:
    """Scope schema drift and untyped routes."""
    scoped["schema_drift"] = _filter(data.get("schema_drift"), matches)
    scoped["untyped_routes"] = _filter(data.get("untyped_routes"), matches)


def _contract_errors(data: dict[str, Any], scoped: dict[str, Any], matches: _Matcher, q: str) -> None:
    """Scope the error taxonomy."""
    err = data.get("error_taxonomy") or {}
    scoped["error_taxonomy"] = {
        "by_status_code": err.get("by_status_code") or {},
        "http_exceptions": _filter(err.get("http_exceptions"), matches),
        "custom_exceptions": _filter(err.get("custom_exceptions"), matches),
        "frontend_handlers": _filter(err.get("frontend_handlers"), matches),
    }


def _contract_db_rw(data: dict[str, Any], scoped: dict[str, Any], matches: _Matcher, q: str) -> None:
    """Scope the DB reader/writer matrix."""
    scoped["db_rw_matrix"] = _filter(data.get("db_rw_matrix"), matches)


def _proto_header(p: dict[str, Any]) -> dict[str, Any]:
    """Reduce a proto contract to its header counts."""
    return {
        "file": p.get("file"),
        "syntax": p.get("syntax"),
        "package": p.get("package"),
        "messages_count": p.get("messages_count", 0),
        "enums_count": p.get("enums_count", 0),
        "rpcs_count": p.get("rpcs_count", 0),
    }


def _contract_proto(data: dict[str, Any], scoped: dict[str, Any], matches: _Matcher, q: str) -> None:
    """Scope the Protobuf contracts (headers only when no query is given)."""
    filtered_protos: list[dict[str, Any]] = []
    for p in data.get("proto_contracts") or []:
        if not isinstance(p, dict):
            continue
        if not q:
            filtered_protos.append(
                {
                    **_proto_header(p),
                    "sample_messages": [m.get("name") for m in (p.get("messages") or [])[:8]],
                    "sample_enums": [e.get("name") for e in (p.get("enums") or [])[:6]],
                }
            )
        elif matches(p):
            filtered_protos.append(
                {
                    **_proto_header(p),
                    "messages": _filter(p.get("messages"), matches)[:12],
                    "enums": _filter(p.get("enums"), matches)[:8],
                    "rpcs": _filter(p.get("rpcs"), matches)[:8],
                }
            )
    scoped["proto_contracts"] = filtered_protos


_CONTRACT_KIND_HANDLERS: dict[str, Callable[[dict[str, Any], dict[str, Any], _Matcher, str], None]] = {
    "schemas": _contract_schemas,
    "drift": _contract_drift,
    "errors": _contract_errors,
    "db_rw": _contract_db_rw,
    "proto": _contract_proto,
}


def _as_dict(data: Any) -> dict[str, Any]:
    """Return ``value`` when it is a dict, else an empty dict."""
    return data if isinstance(data, dict) else {}


def _scoped_runtime_modes(engine: Any, runtime_modes_gen: Any, k: str, query: str, matches: _Matcher) -> dict[str, Any]:
    """Build the scoped payload for ``kind='runtime_modes'``."""
    data = _as_dict(
        _load_or_generate(engine, "runtime-modes.json", runtime_modes_gen)
        if runtime_modes_gen
        else (engine._load_json("runtime-modes.json") or {})
    )
    return {
        "schema_version": data.get("schema_version", "1.0"),
        "generated_at": data.get("generated_at", ""),
        "kind": k,
        "query": query,
        "summary": data.get("summary") or {},
        "modes": _filter(data.get("modes"), matches),
        "feature_flags": _filter(data.get("feature_flags"), matches),
    }


def _scoped_data_contracts(
    engine: Any, data_contracts_gen: Any, k: str, query: str, q: str, matches: _Matcher
) -> dict[str, Any]:
    """Build the scoped payload for the data-contract ``kind`` values."""
    data = _as_dict(
        _load_or_generate(engine, "data-contracts.json", data_contracts_gen)
        if data_contracts_gen
        else (engine._load_json("data-contracts.json") or {})
    )
    scoped: dict[str, Any] = {
        "schema_version": data.get("schema_version", "1.0"),
        "generated_at": data.get("generated_at", ""),
        "kind": k,
        "query": query,
        "summary": data.get("summary") or {},
    }
    _CONTRACT_KIND_HANDLERS[k](data, scoped, matches, q)
    return scoped


def query_contract(
    engine: Any,
    kind: str = "schemas",
    query: str = "",
    detail: str = "summary",
    data_contracts_gen: Any = None,
    runtime_modes_gen: Any = None,
) -> dict[str, Any]:
    """Query Pydantic<->TS schemas, drift, error taxonomy, DB R/W matrix, or runtime modes."""
    k = (kind or "schemas").strip().lower()
    valid_kinds = ("schemas", "drift", "errors", "db_rw", "runtime_modes", "proto")
    if k not in valid_kinds:
        return {
            "ok": False,
            "error": "invalid_kind",
            "kind": k,
            "allowed_kinds": list(valid_kinds),
        }

    q = (query or "").strip().lower()

    def _matches(item: Any) -> bool:
        if not q:
            return True
        return q in json.dumps(item, ensure_ascii=False).lower()

    if k == "runtime_modes":
        scoped = _scoped_runtime_modes(engine, runtime_modes_gen, k, query, _matches)
    else:
        scoped = _scoped_data_contracts(engine, data_contracts_gen, k, query, q, _matches)

    res = apply_detail_budget("portal_contract", scoped, detail=detail)
    if (detail or "summary").strip().lower() == "summary":
        res = _truncate_to_token_cap(res, cap=800)
    return res
