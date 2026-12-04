"""DB schema health (tables without PK / foreign keys)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger

logger = get_logger(__name__)


def analyze_db_health(data_dir: Path) -> dict[str, Any]:
    """Inspect db-schema.json for tables missing primary keys, hypertables, and CAGGs."""
    schema_file = Path(data_dir) / "db-schema.json"
    if not schema_file.exists():
        return {
            "available": False,
            "total_tables": 0,
            "tables_without_pk": [],
            "unreferenced_tables": [],
            "hypertables_count": 0,
            "caggs_count": 0,
            "compressed_count": 0,
            "hypertables": [],
            "caggs": [],
        }
    try:
        schema = json.loads(schema_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.debug("unreadable %s: %s", schema_file, exc)
        return {
            "available": False,
            "total_tables": 0,
            "tables_without_pk": [],
            "unreferenced_tables": [],
            "hypertables_count": 0,
            "caggs_count": 0,
            "compressed_count": 0,
            "hypertables": [],
            "caggs": [],
        }

    tables = schema.get("tables") or []
    no_pk: list[str] = []
    hypertables: list[dict[str, Any]] = []
    caggs: list[dict[str, Any]] = []
    compressed_count = 0
    for tbl in tables:
        if not isinstance(tbl, dict):
            continue
        tname = str(tbl.get("name", "unknown"))
        is_cagg = bool(tbl.get("is_cagg"))
        is_ht = bool(tbl.get("is_hypertable"))
        is_view = bool(tbl.get("is_view"))
        if tbl.get("compression_enabled"):
            compressed_count += 1
        if is_cagg:
            caggs.append(
                {
                    "name": tname,
                    "source_table": tbl.get("source_table"),
                }
            )
        elif is_ht:
            hypertables.append(
                {
                    "name": tname,
                    "time_column": tbl.get("hypertable_time_column"),
                    "chunk_interval": tbl.get("chunk_interval"),
                    "compression_enabled": bool(tbl.get("compression_enabled")),
                }
            )
        if is_view or is_cagg:
            continue
        cols = tbl.get("columns") or []
        has_pk = any(
            (isinstance(c, dict) and (c.get("pk") or c.get("primary_key") or str(c.get("name", "")).lower() == "id"))
            or (isinstance(c, str) and c.lower() == "id")
            for c in cols
        )
        if not has_pk:
            no_pk.append(tname)
    return {
        "available": True,
        "total_tables": len(tables),
        "tables_without_pk": no_pk[:20],
        "hypertables_count": len(hypertables),
        "caggs_count": len(caggs),
        "compressed_count": compressed_count,
        "hypertables": hypertables[:30],
        "caggs": caggs[:30],
    }
