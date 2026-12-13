"""
ADR-082 Wave 3 (AI-6): Data Contracts Generator (100% Python stdlib).

Extracts:
  1. Pydantic <-> TypeScript Schema Registry & Drift Detector
     - Python Pydantic BaseModel / SQLModel classes (fields, types, optional, defaults)
     - TypeScript interfaces & type aliases (.ts, .tsx, .vue <script>)
     - Cross-stack name matching (exact + snake_case <-> camelCase) & schema_drift
     - Untyped API routes returning generic dict / Any or missing response_model
  2. Error Taxonomy
     - HTTPException calls (status_code, detail, file, line, function)
     - Custom exception classes (class *Error / *Exception)
     - Frontend HTTP error status handlers
  3. DB Table -> Readers / Writers / Migrations Matrix
     - Maps tables from db-schema.json + ORM __tablename__ to SQL/ORM readers, writers, migrations

Writes:
  - <data_dir>/data-contracts.json
  - <data_dir>/data_contracts.js (window.DATA_CONTRACTS_DATA)
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from knowledge_portal.generators.data_contracts_common import (  # noqa: F401
    _SQL_MIGRATION_TABLE_RE,
    _SQL_READ_RE,
    _SQL_WRITE_RE,
    SKIP_DIRS,
    TS_EXTENSIONS,
    _extract_base_names,
    _extract_brace_block,
    _is_migration_path,
    _is_test_path,
    _iter_source_files,
    _safe_unparse,
)
from knowledge_portal.generators.data_contracts_proto_parse import *  # noqa: F403
from knowledge_portal.generators.data_contracts_proto_parse import parse_proto_text
from knowledge_portal.generators.data_contracts_python import (  # noqa: F401
    _HTTP_STATUS_NAME_MAP,
    _resolve_status_code,
    _scan_python_contracts,
)


# SQL table extraction regexes

# TypeScript interface / object type declaration header
_TS_INTERFACE_RE = re.compile(
    r"(?:export\s+)?interface\s+(?P<name>[A-Za-z_]\w*)(?:\s*<[^>]*>)?(?:\s+extends\s+[^{]+)?\s*\{",
    re.MULTILINE,
)
_TS_TYPE_OBJ_RE = re.compile(
    r"(?:export\s+)?type\s+(?P<name>[A-Za-z_]\w*)(?:\s*<[^>]*>)?\s*=\s*\{",
    re.MULTILINE,
)
_TS_TYPE_ALIAS_RE = re.compile(
    r"export\s+type\s+(?P<name>[A-Za-z_]\w*)(?:\s*<[^>]*>)?\s*=\s*(?P<body>[^;{\n]+);",
    re.MULTILINE,
)
_TS_FIELD_RE = re.compile(
    r"^\s*(?:readonly\s+)?(?P<name>[A-Za-z_]\w*)(?P<opt>\?)?\s*:\s*(?P<type>[^;,\n]+)",
)
_FE_STATUS_RE = re.compile(
    r"(?:status(?:Code)?\s*===?\s*|case\s+)(?P<code>400|401|403|404|409|422|429|500|502|503|504)\b"
)
_SCRIPT_TAG_RE = re.compile(r"<script\b[^>]*>(.*?)</script>", re.DOTALL | re.IGNORECASE)


def _to_snake(name: str) -> str:
    """Convert ``CamelCase`` to ``snake_case``."""
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()


def _normalize_model_key(name: str) -> str:
    """Normalize a model name (strip Schema/DTO/Model suffixes) for matching across stacks."""
    low = re.sub(r"[^a-z0-9]", "", name.lower())
    for suffix in ("schema", "dto", "model"):
        if len(low) > len(suffix) + 3 and low.endswith(suffix):
            low = low[: -len(suffix)]
            break
    return low


def _canonical_py_type(py_type: str) -> str:
    """Canonical form of a Python type annotation (Optional and ``| None`` removed)."""
    t = py_type.strip()
    t = re.sub(r"\bOptional\[(.*)\]", r"\1", t)
    t = re.sub(r"\s*\|\s*None\b", "", t)
    t = re.sub(r"\bNone\s*\|\s*", "", t)
    t = re.sub(r"\bAnnotated\[([^,\]]+),.*\]", r"\1", t).strip()
    low = t.lower()
    if low in ("str", "string", "uuid", "emailstr", "anyurl", "httpurl", "datetime", "date", "time", "path"):
        return "string"
    if low in ("int", "float", "decimal", "number"):
        return "number"
    if low in ("bool", "boolean"):
        return "boolean"
    if low.startswith(("list[", "sequence[", "tuple[", "set[", "frozenset[")) or low in ("list", "tuple", "set"):
        return "array"
    if low.startswith(("dict[", "mapping[")) or low in ("dict", "mapping", "json"):
        return "object"
    if low in ("any", "object"):
        return "any"
    if low.startswith("literal["):
        return "string"
    return "custom"


def _canonical_ts_type(ts_type: str) -> str:
    """Canonical form of a TypeScript type (null/undefined unions removed)."""
    t = ts_type.strip()
    t = re.sub(r"\s*\|\s*(?:null|undefined)\b", "", t)
    t = re.sub(r"\b(?:null|undefined)\s*\|\s*", "", t).strip()
    low = t.lower()
    if low in ("string", "date") or (t.startswith(("'", '"')) and t.endswith(("'", '"'))):
        return "string"
    if low in ("number", "bigint"):
        return "number"
    if low == "boolean":
        return "boolean"
    if low.endswith("[]") or low.startswith(("array<", "readonlyarray<", "[")):
        return "array"
    if low.startswith(("record<", "{")) or low in ("object",):
        return "object"
    if low in ("any", "unknown"):
        return "any"
    if "|" in t and ("'" in t or '"' in t):
        return "string"
    return "custom"


def _types_compatible(py_type: str, ts_type: str) -> bool:
    """True when a Python and a TypeScript type are considered compatible."""
    cp = _canonical_py_type(py_type)
    ct = _canonical_ts_type(ts_type)
    return bool(cp == ct or cp == "any" or ct == "any" or cp == "custom" or ct == "custom")


def _parse_ts_fields(body: str) -> list[dict[str, Any]]:
    """Parse the fields of a TypeScript interface/type body."""
    fields: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_line in body.splitlines():
        line = raw_line.split("//", 1)[0].strip()
        if not line or line.startswith(("/*", "*", "}", "{", "[")):
            continue
        m = _TS_FIELD_RE.match(line)
        if not m:
            continue
        fname = m.group("name")
        if fname in seen or fname in ("return", "const", "let", "var", "if", "else"):
            continue
        seen.add(fname)
        ftype = m.group("type").strip().rstrip(";,").strip()
        opt = bool(m.group("opt")) or ("| null" in ftype) or ("| undefined" in ftype)
        fields.append(
            {
                "name": fname,
                "type": ftype[:80],
                "optional": opt,
            }
        )
    return fields


def _scan_typescript_types(project_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Scan TypeScript sources for interfaces/types and frontend error handlers (test files skipped)."""
    ts_types: list[dict[str, Any]] = []
    fe_error_handlers: list[dict[str, Any]] = []

    for fpath in _iter_source_files(project_dir, TS_EXTENSIONS):
        rel = fpath.relative_to(project_dir).as_posix()
        if _is_test_path(rel):
            continue
        try:
            raw = fpath.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        if fpath.suffix.lower() == ".vue":
            scripts = _SCRIPT_TAG_RE.findall(raw)
            content = "\n".join(scripts)
        else:
            content = raw

        if not content.strip():
            continue

        # Detect frontend HTTP status code handling
        codes = sorted({int(m.group("code")) for m in _FE_STATUS_RE.finditer(content)})
        if codes:
            fe_error_handlers.append({"file": rel, "status_codes": codes})

        seen_in_file: set[str] = set()
        for kind, pattern in (("interface", _TS_INTERFACE_RE), ("type", _TS_TYPE_OBJ_RE)):
            for m in pattern.finditer(content):
                name = m.group("name")
                if name in seen_in_file:
                    continue
                seen_in_file.add(name)
                line_no = content.count("\n", 0, m.start()) + 1
                block = _extract_brace_block(content, m.end() - 1)
                fields = _parse_ts_fields(block)
                ts_types.append(
                    {
                        "name": name,
                        "kind": kind,
                        "file": rel,
                        "line": line_no,
                        "fields": fields,
                        "field_count": len(fields),
                    }
                )

        for m in _TS_TYPE_ALIAS_RE.finditer(content):
            name = m.group("name")
            if name in seen_in_file:
                continue
            seen_in_file.add(name)
            line_no = content.count("\n", 0, m.start()) + 1
            body = m.group("body").strip()[:100]
            ts_types.append(
                {
                    "name": name,
                    "kind": "type_alias",
                    "file": rel,
                    "line": line_no,
                    "definition": body,
                    "fields": [],
                    "field_count": 0,
                }
            )

    return ts_types, fe_error_handlers


def _scan_migrations(project_dir: Path, all_tables: set[str]) -> dict[str, set[str]]:
    """Map table names to the migration files (SQL or Alembic) that mention them."""
    migrations_by_table: dict[str, set[str]] = defaultdict(set)
    for fpath in _iter_source_files(project_dir, {".sql", ".py"}):
        rel = fpath.relative_to(project_dir).as_posix()
        if not _is_migration_path(rel):
            continue
        try:
            text = fpath.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in _SQL_MIGRATION_TABLE_RE.finditer(text):
            tbl = m.group(1).split(".")[-1].lower()
            if tbl in all_tables:
                migrations_by_table[tbl].add(rel)
        # Alembic op.create_table("table_name", ...)
        for m in re.finditer(
            r"""op\.(?:create_table|alter_column|add_column|drop_table)\s*\(\s*['"](?P<t>[a-zA-Z_]\w*)['"]""", text
        ):
            tbl = m.group("t").lower()
            if tbl in all_tables:
                migrations_by_table[tbl].add(rel)
    return migrations_by_table


def _compute_schema_drift(
    pydantic_models: list[dict[str, Any]],
    ts_types: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compare backend (Pydantic/ORM) and frontend (TypeScript) fields to find schema drift."""
    ts_by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for t in ts_types:
        if t.get("fields"):
            ts_by_key[_normalize_model_key(t["name"])].append(t)

    matched_pairs: list[dict[str, Any]] = []
    drift_items: list[dict[str, Any]] = []

    for pm in pydantic_models:
        if not pm.get("fields"):
            continue
        key = _normalize_model_key(pm["name"])
        candidates = ts_by_key.get(key) or []
        if not candidates:
            continue
        # Prefer exact name match
        best = next((c for c in candidates if c["name"] == pm["name"]), candidates[0])

        py_fields = {_to_snake(f["name"]): f for f in pm["fields"]}
        ts_fields = {_to_snake(f["name"]): f for f in best["fields"]}

        missing_in_ts = sorted(set(py_fields) - set(ts_fields))
        missing_in_py = sorted(set(ts_fields) - set(py_fields))
        type_mismatches: list[dict[str, str]] = []
        for fname in sorted(set(py_fields) & set(ts_fields)):
            pf = py_fields[fname]
            tf = ts_fields[fname]
            if not _types_compatible(pf["type"], tf["type"]):
                type_mismatches.append(
                    {
                        "field": fname,
                        "py_type": pf["type"],
                        "ts_type": tf["type"],
                    }
                )

        has_drift = bool(missing_in_ts or missing_in_py or type_mismatches)
        pair_entry = {
            "pydantic_model": pm["name"],
            "pydantic_file": pm["file"],
            "ts_type": best["name"],
            "ts_file": best["file"],
            "status": "DRIFT" if has_drift else "SYNCED",
            "missing_in_ts": missing_in_ts,
            "missing_in_py": missing_in_py,
            "type_mismatches": type_mismatches,
        }
        matched_pairs.append(pair_entry)
        if has_drift:
            drift_items.append(pair_entry)

    return matched_pairs, drift_items


def scan_proto_contracts(project_dir: Path) -> list[dict[str, Any]]:
    """Scan all `*.proto` files in `project_dir` and extract wire contracts."""
    contracts: list[dict[str, Any]] = []
    for pfile in _iter_source_files(project_dir, {".proto"}):
        rel = str(pfile.relative_to(project_dir)).replace("\\", "/")
        try:
            text = pfile.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        contracts.append(parse_proto_text(rel, text))
    contracts.sort(key=lambda c: str(c["file"]))
    return contracts


def _load_known_tables(data_dir: Path) -> set[str]:
    """Table names (lower-cased) from ``db-schema.json`` when present."""
    known_tables: set[str] = set()
    db_schema_path = data_dir / "db-schema.json"
    if db_schema_path.is_file():
        try:
            raw_db = json.loads(db_schema_path.read_text(encoding="utf-8"))
            for t in raw_db.get("tables") or []:
                if isinstance(t, dict) and t.get("name"):
                    known_tables.add(str(t["name"]).strip().lower())
        except (OSError, json.JSONDecodeError):
            pass
    return known_tables


def _load_total_api_routes(data_dir: Path) -> int:
    """Number of endpoints in ``api-catalog.json`` when present (0 otherwise)."""
    api_cat_path = data_dir / "api-catalog.json"
    if api_cat_path.is_file():
        try:
            raw_api = json.loads(api_cat_path.read_text(encoding="utf-8"))
            return len(raw_api.get("endpoints") or [])
        except (OSError, json.JSONDecodeError):
            pass
    return 0


def _build_db_rw_matrix(
    all_tables: list[str],
    readers_by_table: dict[str, Any],
    writers_by_table: dict[str, Any],
    migrations_by_table: dict[str, Any],
) -> list[dict[str, Any]]:
    """Per-table reader / writer / migration matrix (``is_orphan`` when neither read nor written)."""
    db_rw_matrix: list[dict[str, Any]] = []
    for tbl in all_tables:
        readers = sorted(readers_by_table.get(tbl) or [])
        writers = sorted(writers_by_table.get(tbl) or [])
        migs = sorted(migrations_by_table.get(tbl) or [])
        db_rw_matrix.append(
            {
                "table": tbl,
                "readers": readers[:25],
                "writers": writers[:25],
                "migrations": migs[:15],
                "readers_count": len(readers),
                "writers_count": len(writers),
                "migrations_count": len(migs),
                "is_orphan": len(readers) == 0 and len(writers) == 0,
            }
        )
    return db_rw_matrix


def generate_data_contracts(project_dir: Path, data_dir: Path) -> dict[str, Any]:
    """Scan repository for Pydantic<->TS contracts, Error Taxonomy, and DB R/W Matrix."""
    project_dir = Path(project_dir).resolve()
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)

    known_tables = _load_known_tables(data_dir)
    total_api_routes = _load_total_api_routes(data_dir)

    (
        pydantic_models,
        http_exceptions,
        custom_exceptions,
        untyped_routes,
        orm_class_to_table,
        readers_by_table,
        writers_by_table,
    ) = _scan_python_contracts(project_dir, known_tables)

    ts_types, fe_error_handlers = _scan_typescript_types(project_dir)
    matched_pairs, schema_drift = _compute_schema_drift(pydantic_models, ts_types)
    proto_contracts = scan_proto_contracts(project_dir)
    proto_messages_count = sum(int(c.get("messages_count", 0)) for c in proto_contracts)
    proto_enums_count = sum(int(c.get("enums_count", 0)) for c in proto_contracts)
    proto_rpcs_count = sum(int(c.get("rpcs_count", 0)) for c in proto_contracts)

    all_tables = sorted(known_tables | set(orm_class_to_table.values()))
    migrations_by_table = _scan_migrations(project_dir, set(all_tables))

    db_rw_matrix = _build_db_rw_matrix(all_tables, readers_by_table, writers_by_table, migrations_by_table)

    status_counts = Counter(str(e["status_code"]) for e in http_exceptions)
    denom_routes = max(total_api_routes, len(untyped_routes), 1)
    untyped_pct = round((len(untyped_routes) / denom_routes) * 100.0, 1) if untyped_routes else 0.0

    summary = {
        "pydantic_models_count": len(pydantic_models),
        "ts_types_count": len(ts_types),
        "matched_schemas_count": len(matched_pairs),
        "schema_drift_count": len(schema_drift),
        "untyped_routes_count": len(untyped_routes),
        "untyped_routes_pct": untyped_pct,
        "http_exceptions_count": len(http_exceptions),
        "custom_exceptions_count": len(custom_exceptions),
        "fe_error_handlers_count": len(fe_error_handlers),
        "db_rw_tables_count": len(db_rw_matrix),
        "orphan_tables_count": sum(1 for r in db_rw_matrix if r["is_orphan"]),
        "http_status_breakdown": dict(status_counts.most_common(12)),
        "proto_files_count": len(proto_contracts),
        "proto_messages_count": proto_messages_count,
        "proto_enums_count": proto_enums_count,
        "proto_rpcs_count": proto_rpcs_count,
    }

    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "summary": summary,
        "pydantic_models": pydantic_models,
        "ts_types": ts_types,
        "matched_schemas": matched_pairs,
        "schema_drift": schema_drift,
        "untyped_routes": untyped_routes,
        "error_taxonomy": {
            "by_status_code": dict(status_counts.most_common(20)),
            "http_exceptions": http_exceptions,
            "custom_exceptions": custom_exceptions,
            "frontend_handlers": fe_error_handlers,
        },
        "db_rw_matrix": db_rw_matrix,
        "proto_contracts": proto_contracts,
    }

    json_path = data_dir / "data-contracts.json"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    js_path = data_dir / "data_contracts.js"
    js_path.write_text(
        f"window.DATA_CONTRACTS_DATA = {json.dumps(payload, ensure_ascii=False)};\n",
        encoding="utf-8",
    )
    return payload
