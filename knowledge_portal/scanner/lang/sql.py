"""SQL DDL / TimescaleDB parser."""

from __future__ import annotations

import re
from typing import Any

from knowledge_portal.scanner.lang.base import ParserBase, sanitize_id

_TABLE_BLOCK_RE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z0-9_.\"']+)\s*\((.*?)\)(?:\s*;|\s*$)",
    re.IGNORECASE | re.DOTALL,
)
_TABLE_NAME_RE = re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z0-9_.\"']+)", re.IGNORECASE)
_LINE_FK_RE = re.compile(r"FOREIGN\s+KEY\s*\([^)]+\)\s*REFERENCES\s+([A-Za-z0-9_.\"']+)", re.IGNORECASE)
_ITEM_FK_RE = re.compile(
    r"FOREIGN\s+KEY\s*\(([^\)]+)\)\s*REFERENCES\s+([A-Za-z0-9_.\"']+)\s*(?:\(([^\)]+)\))?",
    re.IGNORECASE,
)
_ITEM_PK_RE = re.compile(r"PRIMARY\s+KEY\s*\(([^\)]+)\)", re.IGNORECASE)
_INLINE_REF_RE = re.compile(r"REFERENCES\s+([A-Za-z0-9_.\"']+)", re.IGNORECASE)

# ADR-080 P0.1: TimescaleDB create_hypertable(...) - handles SELECT/PERFORM, multi-line, DO $$/$ht$, by_range(...)
_HYPERTABLE_RE = re.compile(
    r"create_hypertable\s*\(\s*['\"]([A-Za-z0-9_.\"]+)['\"]\s*,\s*"
    r"(?:by_range\s*\(\s*['\"]([A-Za-z0-9_]+)['\"](?:\s*,\s*INTERVAL\s*['\"]([^'\"]+)['\"])?[^)]*\)|['\"]([A-Za-z0-9_]+)['\"])",
    re.IGNORECASE | re.DOTALL,
)
# ADR-080 P0.1: TimescaleDB Continuous Aggregates (CREATE MATERIALIZED VIEW ... WITH (timescaledb.continuous))
_CAGG_RE = re.compile(
    r"CREATE\s+MATERIALIZED\s+VIEW\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z0-9_.\"']+)\s+"
    r"WITH\s*\([^)]*timescaledb\.continuous[^)]*\)\s+AS\b",
    re.IGNORECASE | re.DOTALL,
)
# ADR-080 P0.1: ALTER TABLE ... ADD COLUMN / ADD CONSTRAINT / PRIMARY KEY / FOREIGN KEY / SET (timescaledb.compress)
_ALTER_RE = re.compile(
    r"ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?([A-Za-z0-9_.\"']+)\s+(.*?);",
    re.IGNORECASE | re.DOTALL,
)
_ADD_COLUMN_RE = re.compile(
    r"ADD\s+COLUMN\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z0-9_\"']+)\s+([A-Za-z0-9_]+)",
    re.IGNORECASE,
)
_ADD_PK_RE = re.compile(
    r"ADD\s+(?:CONSTRAINT\s+[A-Za-z0-9_\"']+\s+)?PRIMARY\s+KEY\s*\(([^\)]+)\)",
    re.IGNORECASE,
)
_ADD_FK_RE = re.compile(
    r"ADD\s+(?:CONSTRAINT\s+([A-Za-z0-9_\"']+)\s+)?FOREIGN\s+KEY\s*\(([^\)]+)\)\s*REFERENCES\s+([A-Za-z0-9_.\"']+)",
    re.IGNORECASE,
)
_COMPRESS_RE = re.compile(r"\bSET\s*\([^)]*timescaledb\.compress", re.IGNORECASE)
_CAGG_SOURCE_RE = re.compile(r"\bFROM\s+([A-Za-z0-9_.\"']+)", re.IGNORECASE)

_NON_COLUMN_KEYWORDS = ("CONSTRAINT", "CHECK", "UNIQUE", "INDEX")


def _bare_name(raw: str) -> str:
    """Strip quotes and the schema prefix from an identifier."""
    return raw.strip("\"'").split(".")[-1]


def _table_node(t_id: str, label_name: str, rel_path: str) -> dict[str, Any]:
    """Build the graph node for a ``CREATE TABLE``."""
    return {
        "id": t_id,
        "label": f"🗄️ {label_name}",
        "type": "table",
        "lang": "sql",
        "path": rel_path,
        "line": 1,
        "doc": "SQL Table",
    }


def _fk_entry(table: str, ref_tbl: str, column: str) -> dict[str, Any]:
    """Build a foreign-key record."""
    return {"name": f"fk_{table}_{ref_tbl}", "source_table": table, "target_table": ref_tbl, "column": column}


class SqlParser(ParserBase):
    """SQL DDL / TimescaleDB parser."""

    def _ensure_table(self, tname: str, is_view: bool = False) -> dict[str, Any]:
        """Return the db_tables entry for ``tname``, creating an empty one on first sight."""
        if tname not in self.db_tables:
            self.db_tables[tname] = {
                "name": tname,
                "schema": "public",
                "is_view": is_view,
                "is_hypertable": False,
                "is_cagg": False,
                "compression_enabled": False,
                "columns": [],
                "foreign_keys": [],
                "readers": [],
                "writers": [],
                "ddl_sources": [],
            }
        return self.db_tables[tname]

    @staticmethod
    def _add_ddl_source(tbl_entry: dict[str, Any], rel_path: str, kind: str) -> None:
        """Record that ``rel_path`` defines/alters the table (once per kind)."""
        entry = {"file": rel_path, "kind": kind}
        if entry not in tbl_entry["ddl_sources"]:
            tbl_entry["ddl_sources"].append(entry)

    def _parse_tables_by_line(self, content: str, rel_path: str) -> None:
        """Fallback when no ``CREATE TABLE (...)`` block closes: scan line by line for tables and FKs."""
        current_table: str | None = None
        current_raw: str | None = None
        for line in content.splitlines():
            m_tbl = _TABLE_NAME_RE.search(line)
            if m_tbl:
                current_raw = m_tbl.group(1).strip("\"'").split(".")[-1]
                t_id = f"sql_tbl_{sanitize_id(rel_path)}_{current_raw}"
                current_table = t_id
                self.nodes.append(_table_node(t_id, current_raw, rel_path))
                self._add_ddl_source(self._ensure_table(current_raw), rel_path, "CREATE_TABLE")
                continue

            m_fk = _LINE_FK_RE.search(line)
            if m_fk and current_table and current_raw:
                ref_tbl = _bare_name(m_fk.group(1))
                self.edges.append({"source": current_table, "target": ref_tbl, "type": "foreign_key"})
                self.db_tables[current_raw]["foreign_keys"].append(
                    {"name": f"fk_{current_raw}_{ref_tbl}", "source_table": current_raw, "target_table": ref_tbl}
                )

    def _parse_column_item(
        self,
        item: str,
        raw_tbl: str,
        t_id: str,
        columns: list[dict[str, Any]],
        fks: list[dict[str, Any]],
        pk_cols: set[str],
    ) -> None:
        """Interpret one line of a ``CREATE TABLE`` body (FK clause, PK clause or column definition)."""
        fk_m = _ITEM_FK_RE.search(item)
        if fk_m:
            ref_tbl = _bare_name(fk_m.group(2))
            fks.append(_fk_entry(raw_tbl, ref_tbl, fk_m.group(1).strip()))
            self.edges.append({"source": t_id, "target": ref_tbl, "type": "foreign_key"})
            return

        pk_m = _ITEM_PK_RE.search(item)
        if pk_m:
            pk_cols.update(c.strip().strip("\"'") for c in pk_m.group(1).split(","))
            return

        parts = item.split()
        if not parts or parts[0].upper() in _NON_COLUMN_KEYWORDS:
            return
        cname = parts[0].strip("\"'")
        ctype = parts[1] if len(parts) > 1 else "TEXT"
        is_pk = "PRIMARY KEY" in item.upper()
        if is_pk:
            pk_cols.add(cname)
        nullable = "NOT NULL" not in item.upper() and not is_pk

        inline_ref = _INLINE_REF_RE.search(item)
        if inline_ref:
            ref_tbl = _bare_name(inline_ref.group(1))
            fks.append(_fk_entry(raw_tbl, ref_tbl, cname))
            self.edges.append({"source": t_id, "target": ref_tbl, "type": "foreign_key"})

        columns.append({"name": cname, "type": ctype.upper(), "pk": is_pk, "nullable": nullable})

    def _merge_columns(self, tbl_entry: dict[str, Any], columns: list[dict[str, Any]]) -> None:
        """Merge parsed columns into the table entry (first definition wins; later PKs are OR-ed in)."""
        existing_col_names = {c["name"] for c in tbl_entry["columns"]}
        for col in columns:
            if col["name"] not in existing_col_names:
                tbl_entry["columns"].append(col)
                existing_col_names.add(col["name"])
            elif col.get("pk"):
                for ec in tbl_entry["columns"]:
                    if ec["name"] == col["name"]:
                        ec["pk"] = True

    def _parse_table_block(self, m: re.Match[str], rel_path: str) -> None:
        """Handle one ``CREATE TABLE name (...)`` block."""
        raw_tbl = _bare_name(m.group(1))
        t_id = f"sql_tbl_{sanitize_id(rel_path)}_{raw_tbl}"
        self.nodes.append(_table_node(t_id, raw_tbl, rel_path))

        columns: list[dict[str, Any]] = []
        fks: list[dict[str, Any]] = []
        pk_cols: set[str] = set()
        for stmt in m.group(2).splitlines():
            if stmt.strip():
                self._parse_column_item(stmt.strip().rstrip(","), raw_tbl, t_id, columns, fks, pk_cols)

        for col in columns:
            if col["name"] in pk_cols:
                col["pk"] = True

        tbl_entry = self._ensure_table(raw_tbl)
        self._merge_columns(tbl_entry, columns)
        for fk in fks:
            if fk not in tbl_entry["foreign_keys"]:
                tbl_entry["foreign_keys"].append(fk)
        self._add_ddl_source(tbl_entry, rel_path, "CREATE_TABLE")

    def _parse_hypertables(self, clean: str, rel_path: str) -> None:
        """Handle TimescaleDB ``create_hypertable(...)`` calls."""
        for m_ht in _HYPERTABLE_RE.finditer(clean):
            tbl_entry = self._ensure_table(_bare_name(m_ht.group(1)))
            tbl_entry["is_hypertable"] = True
            time_col = m_ht.group(2) or m_ht.group(4)
            if time_col:
                tbl_entry["hypertable_time_column"] = time_col
            if m_ht.group(3):
                tbl_entry["chunk_interval"] = m_ht.group(3)
            self._add_ddl_source(tbl_entry, rel_path, "CREATE_HYPERTABLE")

    def _parse_caggs(self, clean: str, rel_path: str) -> None:
        """Handle TimescaleDB continuous aggregates."""
        for m_cagg in _CAGG_RE.finditer(clean):
            cagg_name = _bare_name(m_cagg.group(1))
            tbl_entry = self._ensure_table(cagg_name, is_view=True)
            tbl_entry["is_view"] = True
            tbl_entry["is_hypertable"] = True
            tbl_entry["is_cagg"] = True
            self._add_ddl_source(tbl_entry, rel_path, "CREATE_CAGG")
            c_id = f"sql_cagg_{sanitize_id(rel_path)}_{cagg_name}"
            self.nodes.append(
                {
                    "id": c_id,
                    "label": f"📊 {cagg_name}",
                    "type": "table",
                    "lang": "sql",
                    "path": rel_path,
                    "line": 1,
                    "doc": "TimescaleDB Continuous Aggregate (CAGG)",
                }
            )
            tail = clean[m_cagg.end() : m_cagg.end() + 500]
            m_src = _CAGG_SOURCE_RE.search(tail)
            if m_src:
                src_tbl = _bare_name(m_src.group(1))
                tbl_entry["source_table"] = src_tbl
                self.edges.append({"source": c_id, "target": src_tbl, "type": "cagg_source"})

    @staticmethod
    def _alter_add_columns(tbl_entry: dict[str, Any], alt_body: str) -> bool:
        """Apply ``ADD COLUMN`` clauses; return True when a column was added."""
        touched = False
        for m_col in _ADD_COLUMN_RE.finditer(alt_body):
            cname = m_col.group(1).strip("\"'")
            if not any(c["name"] == cname for c in tbl_entry["columns"]):
                tbl_entry["columns"].append(
                    {
                        "name": cname,
                        "type": m_col.group(2).upper(),
                        "pk": False,
                        "nullable": "NOT NULL" not in alt_body[m_col.start() : m_col.end() + 40].upper(),
                    }
                )
                touched = True
        return touched

    @staticmethod
    def _alter_add_primary_keys(tbl_entry: dict[str, Any], alt_body: str) -> bool:
        """Apply ``ADD [CONSTRAINT x] PRIMARY KEY (...)`` clauses; return True when any matched."""
        touched = False
        for m_pk in _ADD_PK_RE.finditer(alt_body):
            pk_set = {c.strip().strip("\"'") for c in m_pk.group(1).split(",") if c.strip()}
            for c in tbl_entry["columns"]:
                if c["name"] in pk_set:
                    c["pk"] = True
            for pk_c in pk_set:
                if not any(c["name"] == pk_c for c in tbl_entry["columns"]):
                    tbl_entry["columns"].append({"name": pk_c, "type": "TEXT", "pk": True, "nullable": False})
            touched = True
        return touched

    def _alter_add_foreign_keys(self, tbl_entry: dict[str, Any], alt_tbl: str, alt_body: str, rel_path: str) -> bool:
        """Apply ``ADD [CONSTRAINT x] FOREIGN KEY (...) REFERENCES t`` clauses; return True when any matched."""
        touched = False
        for m_fk in _ADD_FK_RE.finditer(alt_body):
            fk_name = (m_fk.group(1) or f"fk_{alt_tbl}_{m_fk.group(3)}").strip("\"'")
            ref_tbl = _bare_name(m_fk.group(3))
            fk_obj = {
                "name": fk_name,
                "source_table": alt_tbl,
                "target_table": ref_tbl,
                "column": m_fk.group(2).strip().strip("\"'"),
            }
            if fk_obj not in tbl_entry["foreign_keys"]:
                tbl_entry["foreign_keys"].append(fk_obj)
                self.edges.append(
                    {
                        "source": f"sql_tbl_{sanitize_id(rel_path)}_{alt_tbl}",
                        "target": ref_tbl,
                        "type": "foreign_key",
                    }
                )
            touched = True
        return touched

    def _parse_alter_tables(self, clean: str, rel_path: str) -> None:
        """Handle ``ALTER TABLE`` statements (columns, keys, TimescaleDB compression)."""
        for m_alt in _ALTER_RE.finditer(clean):
            alt_tbl = _bare_name(m_alt.group(1))
            alt_body = m_alt.group(2)
            tbl_entry = self._ensure_table(alt_tbl)
            touched = self._alter_add_columns(tbl_entry, alt_body)
            touched = self._alter_add_primary_keys(tbl_entry, alt_body) or touched
            touched = self._alter_add_foreign_keys(tbl_entry, alt_tbl, alt_body, rel_path) or touched
            if _COMPRESS_RE.search(alt_body):
                tbl_entry["compression_enabled"] = True
                tbl_entry["is_hypertable"] = True
                touched = True
            if touched:
                self._add_ddl_source(tbl_entry, rel_path, "ALTER_TABLE")

    def parse_sql(self, content: str, rel_path: str) -> None:
        """Parse SQL DDL: tables, keys, TimescaleDB hypertables / continuous aggregates and ALTER TABLE."""
        clean = re.sub(r"--.*", "", content)  # strip comments
        clean = re.sub(r"/\*.*?\*/", "", clean, flags=re.DOTALL)

        matches = list(_TABLE_BLOCK_RE.finditer(clean))
        if not matches:
            self._parse_tables_by_line(content, rel_path)
        else:
            for m in matches:
                self._parse_table_block(m, rel_path)

        self._parse_hypertables(clean, rel_path)
        self._parse_caggs(clean, rel_path)
        self._parse_alter_tables(clean, rel_path)
