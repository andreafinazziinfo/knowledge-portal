"""Backend downstream extraction (SQL tables, Redis keys, Celery tasks) for vertical slices."""

from __future__ import annotations

import ast

from knowledge_portal.core import astcache
import re
from pathlib import Path
from typing import Any

# Backend SQL / Redis / Celery lightweight extractors
_SQL_TABLE_RE = re.compile(
    r"""\b(?:FROM|JOIN|INTO|UPDATE)\s+(?:ONLY\s+)?(?:public\.)?([a-z_][a-z0-9_]{2,})\b""",
    re.IGNORECASE,
)


_SQL_STOPWORDS = {
    "select",
    "where",
    "values",
    "set",
    "table",
    "index",
    "view",
    "dual",
    "lateral",
    "unnest",
    "generate_series",
    "json_each",
    "jsonb_each",
    "excluded",
    "information_schema",
    "pg_catalog",
    "pg_class",
}


_REDIS_KEY_RE = re.compile(
    r"""\b(?:redis|redis_client|cache|rc|r)\.(?:get|set|setex|setnx|hget|hset|hgetall|delete|expire|lock|publish)\s*\(\s*(?:f)?['"]([^'"]{2,80})['"]"""
)


_CELERY_CALL_RE = re.compile(r"""\b([a-zA-Z_][a-zA-Z0-9_]*)\.(?:delay|apply_async)\s*\(""")


_SEND_TASK_RE = re.compile(r"""\.send_task\s*\(\s*['"]([^'"]+)['"]""")


def _scan_handler_file(
    project_dir: Path,
    handler_file: str,
    db_tables_by_file: dict[str, set[str]],
    known_tables: set[str],
) -> dict[str, Any]:
    """Services, Celery tasks, Redis keys and DB tables referenced by a handler's own source file."""
    services: set[str] = set()
    celery_tasks: set[str] = set()
    redis_keys: set[str] = set()
    db_tables: set[str] = set(db_tables_by_file.get(handler_file, set()))

    fpath = project_dir / handler_file
    if fpath.exists() and fpath.suffix == ".py":
        try:
            text = fpath.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        for tm in _CELERY_CALL_RE.finditer(text):
            celery_tasks.add(tm.group(1))
        for sm in _SEND_TASK_RE.finditer(text):
            celery_tasks.add(sm.group(1))
        for rm in _REDIS_KEY_RE.finditer(text):
            redis_keys.add(rm.group(1))
        for qm in _SQL_TABLE_RE.finditer(text):
            tbl = qm.group(1).lower()
            if tbl not in _SQL_STOPWORDS and (not known_tables or tbl in known_tables):
                db_tables.add(tbl)
        try:
            tree = astcache.parse(text)
            for node in astcache.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module:
                    mod = node.module
                    if any(
                        k in mod for k in (".services", ".workers", ".repositories", ".db", ".domain", ".ingestion")
                    ):
                        services.add(mod)
        except SyntaxError:
            pass

    return {
        "services": sorted(services)[:12],
        "celery_tasks": sorted(celery_tasks)[:10],
        "redis_keys": sorted(redis_keys)[:10],
        "db_tables": sorted(db_tables)[:12],
    }


def _extract_backend_downstream(
    project_dir: Path,
    handler_file: str,
    handler_name: str,
    call_graph_chains: dict[str, dict[str, Any]],
    db_tables_by_file: dict[str, set[str]],
    known_tables: set[str],
    backend_cache: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Resolve Layer 5 (services & Celery tasks) and Layer 6 (Redis keys & DB tables)."""
    if handler_file in backend_cache:
        base = backend_cache[handler_file]
    else:
        base = _scan_handler_file(project_dir, handler_file, db_tables_by_file, known_tables)
        backend_cache[handler_file] = base

    chain_key = f"{handler_file}::{handler_name}"
    chain = call_graph_chains.get(chain_key)
    if not chain:
        return base

    services_set = set(base["services"])
    tables_set = set(base["db_tables"])
    for t in chain.get("db_tables", []) or []:
        tables_set.add(str(t))
    for step in chain.get("steps", []) or []:
        if not isinstance(step, dict):
            continue
        sfile = str(step.get("file", ""))
        if sfile and sfile != handler_file:
            services_set.add(sfile)
            tables_set.update(db_tables_by_file.get(sfile, set()))
        for t in step.get("db_tables", []) or []:
            tables_set.add(str(t))

    return {
        "services": sorted(services_set)[:12],
        "celery_tasks": base["celery_tasks"],
        "redis_keys": base["redis_keys"],
        "db_tables": sorted(tables_set)[:12],
    }
