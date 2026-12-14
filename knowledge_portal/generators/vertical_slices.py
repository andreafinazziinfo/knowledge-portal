"""
ADR-082 Wave 2 (AI-3): Cross-Stack 6-Layer Vertical Slice Generator (100% Python stdlib).

Builds deterministic end-to-end chains across:
  1. UI View / Component (.vue, .tsx, .jsx)
  2. State Store / Composable (Pinia, Redux, Zustand, composables)
  3. Frontend API Client Call (fetch, axios, custom fetch wrappers)
  4. Backend HTTP Route (FastAPI / Flask / Express via api-catalog.json)
  5. Service / Async Task (call-graph.json + AST task triggers)
  6. Storage Layer (Redis keys + SQL / ORM tables via db-schema.json)

Writes:
  - <data_dir>/vertical-slices.json
  - <data_dir>/vertical_slices.js (window.VERTICAL_SLICES_DATA)
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.generators.vertical_slices_backend import (
    _CELERY_CALL_RE as _CELERY_CALL_RE,
)
from knowledge_portal.generators.vertical_slices_backend import (
    _REDIS_KEY_RE as _REDIS_KEY_RE,
)
from knowledge_portal.generators.vertical_slices_backend import (
    _SEND_TASK_RE as _SEND_TASK_RE,
)
from knowledge_portal.generators.vertical_slices_backend import (
    _SQL_STOPWORDS as _SQL_STOPWORDS,
)
from knowledge_portal.generators.vertical_slices_backend import (
    _SQL_TABLE_RE as _SQL_TABLE_RE,
)
from knowledge_portal.generators.vertical_slices_backend import (
    _extract_backend_downstream as _extract_backend_downstream,
)
from knowledge_portal.generators.vertical_slices_fe import (
    _API_HELPER_RE as _API_HELPER_RE,
)
from knowledge_portal.generators.vertical_slices_fe import (
    _API_URL_LITERAL_RE as _API_URL_LITERAL_RE,
)
from knowledge_portal.generators.vertical_slices_fe import (
    _AXIOS_CALL_RE as _AXIOS_CALL_RE,
)
from knowledge_portal.generators.vertical_slices_fe import (
    _DEFINE_STORE_RE as _DEFINE_STORE_RE,
)
from knowledge_portal.generators.vertical_slices_fe import (
    _IMPORT_RE as _IMPORT_RE,
)
from knowledge_portal.generators.vertical_slices_fe import (
    _METHOD_OPT_RE as _METHOD_OPT_RE,
)
from knowledge_portal.generators.vertical_slices_fe import (
    _REDUX_SLICE_RE as _REDUX_SLICE_RE,
)
from knowledge_portal.generators.vertical_slices_fe import (
    _WS_URL_LITERAL_RE as _WS_URL_LITERAL_RE,
)
from knowledge_portal.generators.vertical_slices_fe import (
    _ZUSTAND_STORE_RE as _ZUSTAND_STORE_RE,
)
from knowledge_portal.generators.vertical_slices_fe import (
    COMPONENT_EXTENSIONS as COMPONENT_EXTENSIONS,
)
from knowledge_portal.generators.vertical_slices_fe import (
    FE_EXTENSIONS as FE_EXTENSIONS,
)
from knowledge_portal.generators.vertical_slices_fe import (
    SKIP_DIRS as SKIP_DIRS,
)
from knowledge_portal.generators.vertical_slices_fe import (
    _extract_fe_calls as _extract_fe_calls,
)
from knowledge_portal.generators.vertical_slices_fe import (
    _extract_store_info as _extract_store_info,
)
from knowledge_portal.generators.vertical_slices_fe import (
    _should_skip_file as _should_skip_file,
)
from knowledge_portal.generators.vertical_slices_fe import (
    _walk_files as _walk_files,
)
from knowledge_portal.generators.vertical_slices_fe import (
    normalize_api_path as normalize_api_path,
)
from knowledge_portal.generators.vertical_slices_fe import (
    strip_api_prefix as strip_api_prefix,
)

logger = get_logger(__name__)


def _match_endpoint(
    fe_call: dict[str, Any],
    exact_index: dict[tuple[str, str], dict[str, Any]],
    stripped_index: dict[tuple[str, str], dict[str, Any]],
    path_only_index: dict[str, list[dict[str, Any]]],
    stripped_path_only_index: dict[str, list[dict[str, Any]]],
) -> tuple[dict[str, Any] | None, float]:
    """Match a normalized frontend call against indexed backend endpoints."""
    method = fe_call["method"]
    norm = fe_call["norm_path"]
    stripped = strip_api_prefix(norm)
    is_param = "{param}" in norm

    if (method, norm) in exact_index:
        return exact_index[(method, norm)], (0.85 if is_param else 1.0)
    if (method, stripped) in stripped_index:
        return stripped_index[(method, stripped)], (0.85 if is_param else 1.0)
    if norm in path_only_index:
        eps = path_only_index[norm]
        chosen = next((e for e in eps if e.get("method") == "GET"), eps[0])
        return chosen, (0.85 if is_param else 1.0)
    if stripped in stripped_path_only_index:
        eps = stripped_path_only_index[stripped]
        chosen_exact: dict[str, Any] | None = next((e for e in eps if e.get("method") == method), None)
        if chosen_exact is not None:
            return chosen_exact, (0.85 if is_param else 1.0)
        chosen = next((e for e in eps if e.get("method") == "GET"), eps[0])
        if method == "ANY":
            return chosen, (0.85 if is_param else 1.0)
        return chosen, 0.85

    return None, 0.0


def _infer_feature(endpoint_path: str, tag: str) -> str:
    """Feature name of an endpoint (from its tag, else the first path segment)."""
    if tag and tag.lower() not in ("default", "api", "general"):
        return tag.lower().replace(" ", "-")
    stripped = strip_api_prefix(endpoint_path).strip("/")
    if not stripped:
        return "root"
    return stripped.split("/", 1)[0].lower()


@dataclass
class _EndpointIndexes:
    """Lookup tables over api-catalog endpoints used by ``_match_endpoint``."""

    exact: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    stripped: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    path_only: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    stripped_path_only: dict[str, list[dict[str, Any]]] = field(default_factory=dict)


def _build_endpoint_indexes(api_endpoints: list[dict[str, Any]]) -> _EndpointIndexes:
    """Index API endpoints by method and normalized path for matching."""
    idx = _EndpointIndexes()
    for ep in api_endpoints:
        if not isinstance(ep, dict) or not ep.get("path"):
            continue
        method = str(ep.get("method", "GET")).upper()
        norm = normalize_api_path(str(ep["path"]))
        stripped = strip_api_prefix(norm)
        idx.exact.setdefault((method, norm), ep)
        idx.stripped.setdefault((method, stripped), ep)
        idx.path_only.setdefault(norm, []).append(ep)
        idx.stripped_path_only.setdefault(stripped, []).append(ep)
    return idx


def _load_api_endpoints(data_dir: Path) -> list[dict[str, Any]]:
    """Endpoints from api-catalog.json (empty when missing or invalid)."""
    api_file = data_dir / "api-catalog.json"
    if not api_file.exists():
        return []
    try:
        api_data = json.loads(api_file.read_text(encoding="utf-8"))
        endpoints: list[dict[str, Any]] = api_data.get("endpoints", []) or []
    except (OSError, json.JSONDecodeError) as exc:
        logger.debug("ignore unreadable %s: %s", api_file, exc)
        return []
    return endpoints


def _load_call_graph_chains(data_dir: Path) -> dict[str, dict[str, Any]]:
    """Call chains by entry id from call-graph.json (empty when missing or invalid)."""
    chains: dict[str, dict[str, Any]] = {}
    cg_file = data_dir / "call-graph.json"
    if cg_file.exists():
        try:
            cg_data = json.loads(cg_file.read_text(encoding="utf-8"))
            for ch in cg_data.get("chains", []) or []:
                if isinstance(ch, dict) and ch.get("entry_id"):
                    chains[str(ch["entry_id"])] = ch
        except (OSError, json.JSONDecodeError) as exc:
            logger.debug("ignore unreadable %s: %s", cg_file, exc)
    return chains


def _load_db_tables(data_dir: Path) -> tuple[dict[str, set[str]], set[str]]:
    """Return (tables touched per source file, all known table names) from db-schema.json."""
    db_tables_by_file: dict[str, set[str]] = {}
    known_tables: set[str] = set()
    db_file = data_dir / "db-schema.json"
    if not db_file.exists():
        return db_tables_by_file, known_tables
    try:
        db_data = json.loads(db_file.read_text(encoding="utf-8"))
        tables = db_data.get("tables", [])
        if isinstance(tables, dict):
            tables_iter = list(tables.values())
        elif isinstance(tables, list):
            tables_iter = tables
        else:
            tables_iter = []
        for tbl in tables_iter:
            if not isinstance(tbl, dict) or not tbl.get("name"):
                continue
            tname = str(tbl["name"]).lower()
            known_tables.add(tname)
            for rw_key in ("readers", "writers"):
                for ref in tbl.get(rw_key, []) or []:
                    ref_str = str(ref.get("file", "") if isinstance(ref, dict) else ref)
                    if ref_str:
                        db_tables_by_file.setdefault(ref_str.split(":", 1)[0], set()).add(tname)
    except (OSError, json.JSONDecodeError) as exc:
        logger.debug("ignore unreadable %s: %s", db_file, exc)
    return db_tables_by_file, known_tables


@dataclass
class _FrontendScan:
    """Frontend facts: stores, API calls, imports and component files."""

    stores_by_file: dict[str, dict[str, Any]] = field(default_factory=dict)
    stores_by_symbol: dict[str, str] = field(default_factory=dict)
    stores_by_stem: dict[str, str] = field(default_factory=dict)
    all_fe_calls: list[dict[str, Any]] = field(default_factory=list)
    file_imports: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    component_files: set[str] = field(default_factory=set)


def _scan_frontend(project_dir: Path) -> _FrontendScan:
    """Scan frontend files for API calls, stores, imports and components."""
    fe = _FrontendScan()
    for fpath in _walk_files(project_dir, FE_EXTENSIONS):
        rel = fpath.relative_to(project_dir).as_posix()
        try:
            content = fpath.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        if fpath.suffix.lower() in COMPONENT_EXTENSIONS:
            fe.component_files.add(rel)

        calls = _extract_fe_calls(content, rel)
        fe.all_fe_calls.extend(calls)
        fe.file_imports[rel] = [(im.group("spec"), im.group("mod")) for im in _IMPORT_RE.finditer(content)]

        if fpath.suffix.lower() in {".ts", ".js"}:
            sinfo = _extract_store_info(content, rel, calls)
            if sinfo:
                fe.stores_by_file[rel] = sinfo
                fe.stores_by_symbol[sinfo["name"]] = rel
                fe.stores_by_stem[fpath.stem] = rel
    return fe


def _map_consumers(fe: _FrontendScan) -> dict[str, set[str]]:
    """Map components -> stores & API client files (fills store ``consumers``)."""
    consumers_by_file: dict[str, set[str]] = {}
    for fe_file, imps in fe.file_imports.items():
        for spec, mod in imps:
            stem = Path(mod).stem
            target_store_file = fe.stores_by_stem.get(stem)
            if not target_store_file:
                for sym, sfile in fe.stores_by_symbol.items():
                    if sym in spec:
                        target_store_file = sfile
                        break
            if target_store_file and target_store_file != fe_file:
                if fe_file in fe.component_files:
                    fe.stores_by_file[target_store_file]["consumers"].append(fe_file)
                consumers_by_file.setdefault(target_store_file, set()).add(fe_file)
            elif stem:
                consumers_by_file.setdefault(stem, set()).add(fe_file)

    for sinfo in fe.stores_by_file.values():
        sinfo["consumers"] = sorted(set(sinfo["consumers"]))
    return consumers_by_file


def _new_slice(
    ep_method: str,
    ep_path: str,
    conf: float,
    matched_ep: dict[str, Any],
    downstream: dict[str, Any],
) -> dict[str, Any]:
    """Create the slice record of one endpoint (backend route, services, storage)."""
    return {
        "id": f"{ep_method} {ep_path}",
        "feature": _infer_feature(ep_path, str(matched_ep.get("tag", ""))),
        "method": ep_method,
        "endpoint": ep_path,
        "confidence": conf,
        "layers": {
            "components": [],
            "stores": [],
            "api_clients": [],
            "backend_route": {
                "file": str(matched_ep.get("file", "")),
                "handler": str(matched_ep.get("handler", "")),
                "line": int(matched_ep.get("line", 0) or 0),
                "auth": str(matched_ep.get("auth", "Unknown")),
            },
            "services_and_tasks": {
                "services": downstream["services"],
                "celery_tasks": downstream["celery_tasks"],
            },
            "storage": {
                "redis_keys": downstream["redis_keys"],
                "db_tables": downstream["db_tables"],
            },
        },
    }


def _add_store_layer(sl: dict[str, Any], sinfo: dict[str, Any], store_file: str) -> None:
    """Attach a store (and its consuming components) to a slice."""
    store_label = f"{sinfo['name']} ({store_file})"
    if store_label not in sl["layers"]["stores"]:
        sl["layers"]["stores"].append(store_label)
    for comp in sinfo["consumers"]:
        if comp not in sl["layers"]["components"]:
            sl["layers"]["components"].append(comp)


def _link_call_to_layers(
    sl: dict[str, Any], call: dict[str, Any], fe: _FrontendScan, consumers_by_file: dict[str, set[str]]
) -> None:
    """Attach the API client reference plus the store/component layers behind one frontend call."""
    fe_file = call["file"]
    client_ref = f"{fe_file}:{call['line']}"
    if client_ref not in sl["layers"]["api_clients"]:
        sl["layers"]["api_clients"].append(client_ref)

    if fe_file in fe.stores_by_file:
        _add_store_layer(sl, fe.stores_by_file[fe_file], fe_file)
    elif fe_file in fe.component_files:
        if fe_file not in sl["layers"]["components"]:
            sl["layers"]["components"].append(fe_file)
    else:
        stem = Path(fe_file).stem
        for consumer in sorted(consumers_by_file.get(stem, set())):
            if consumer in fe.stores_by_file:
                _add_store_layer(sl, fe.stores_by_file[consumer], consumer)
            elif consumer in fe.component_files and consumer not in sl["layers"]["components"]:
                sl["layers"]["components"].append(consumer)


def generate_vertical_slices(project_dir: Path, data_dir: Path) -> dict[str, Any]:
    """Generate cross-stack 6-layer vertical slices and write JSON + JS artifacts."""
    project_dir = Path(project_dir).resolve()
    data_dir = Path(data_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    idx = _build_endpoint_indexes(_load_api_endpoints(data_dir))
    call_graph_chains = _load_call_graph_chains(data_dir)
    db_tables_by_file, known_tables = _load_db_tables(data_dir)

    fe = _scan_frontend(project_dir)
    consumers_by_file = _map_consumers(fe)
    stores_by_file = fe.stores_by_file
    component_files = fe.component_files

    # 6. Match frontend calls to backend endpoints -> cross_stack_edges & 6-layer slices
    cross_stack_edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str, str]] = set()
    slices_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    unmatched_calls: list[dict[str, Any]] = []
    backend_cache: dict[str, dict[str, Any]] = {}
    exact_matches = 0
    param_matches = 0

    for call in fe.all_fe_calls:
        matched_ep, conf = _match_endpoint(call, idx.exact, idx.stripped, idx.path_only, idx.stripped_path_only)
        if matched_ep is None:
            unmatched_calls.append(
                {
                    "file": call["file"],
                    "line": call["line"],
                    "method": call["method"],
                    "norm_path": call["norm_path"],
                }
            )
            continue

        ep_method = str(matched_ep.get("method", "GET")).upper()
        ep_path = str(matched_ep.get("path", ""))
        ep_file = str(matched_ep.get("file", ""))
        ep_handler = str(matched_ep.get("handler", ""))

        edge_key = (call["file"], ep_file, ep_method, ep_path)
        if edge_key not in seen_edges:
            seen_edges.add(edge_key)
            if conf >= 1.0:
                exact_matches += 1
            else:
                param_matches += 1
            cross_stack_edges.append(
                {
                    "source": call["file"],
                    "target": ep_file,
                    "type": "FE_CALLS_API",
                    "method": ep_method,
                    "path": ep_path,
                    "frontend_url": call["norm_path"],
                    "handler": ep_handler,
                    "confidence": conf,
                    "line": call["line"],
                }
            )

        slice_key = (ep_method, ep_path)
        if slice_key not in slices_by_key:
            downstream = _extract_backend_downstream(
                project_dir=project_dir,
                handler_file=ep_file,
                handler_name=ep_handler,
                call_graph_chains=call_graph_chains,
                db_tables_by_file=db_tables_by_file,
                known_tables=known_tables,
                backend_cache=backend_cache,
            )
            slices_by_key[slice_key] = _new_slice(ep_method, ep_path, conf, matched_ep, downstream)

        sl = slices_by_key[slice_key]
        if conf > sl["confidence"]:
            sl["confidence"] = conf
        _link_call_to_layers(sl, call, fe, consumers_by_file)

    slices = sorted(
        slices_by_key.values(),
        key=lambda s: (s["feature"], s["endpoint"], s["method"]),
    )
    for sl in slices:
        sl["layers"]["components"] = sorted(sl["layers"]["components"])[:15]
        sl["layers"]["stores"] = sorted(sl["layers"]["stores"])[:10]
        sl["layers"]["api_clients"] = sl["layers"]["api_clients"][:10]

    by_feature: dict[str, int] = {}
    for sl in slices:
        by_feature[sl["feature"]] = by_feature.get(sl["feature"], 0) + 1

    stores_list = sorted(stores_by_file.values(), key=lambda s: (-s["loc"], s["name"]))
    god_stores_count = sum(1 for s in stores_list if s["is_god_store"])

    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": {
            "total_slices": len(slices),
            "cross_stack_edges_count": len(cross_stack_edges),
            "exact_matches": exact_matches,
            "parameterized_matches": param_matches,
            "stores_count": len(stores_list),
            "god_stores_count": god_stores_count,
            "components_count": len(component_files),
            "matched_endpoints_count": len(slices),
            "unmatched_fe_calls_count": len(unmatched_calls),
            "features_count": len(by_feature),
            "by_feature": dict(sorted(by_feature.items(), key=lambda kv: -kv[1])[:20]),
        },
        "slices": slices,
        "cross_stack_edges": cross_stack_edges,
        "stores": stores_list,
        "unmatched_calls": unmatched_calls[:100],
    }

    json_path = data_dir / "vertical-slices.json"
    js_path = data_dir / "vertical_slices.js"
    json_text = json.dumps(payload, indent=2)
    json_path.write_text(json_text, encoding="utf-8")
    js_path.write_text(f"window.VERTICAL_SLICES_DATA = {json_text};\n", encoding="utf-8")
    return payload
