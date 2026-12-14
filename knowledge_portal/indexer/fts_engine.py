"""
Zero-Dependency SQLite FTS5 Search Engine (BM25 + Prefix Matching).
Indexes omni-search-index.json (entities/items) and graph.json nodes into
omni-search.fts.sqlite with automatic mtime invalidation and read-only /tmp fallback.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
import threading
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger

logger = get_logger(__name__)

#: Longest query the engine considers; the rest is ignored (FTS only uses the first 8 tokens anyway and
#: SQLite's LIKE rejects huge patterns).
MAX_QUERY_CHARS = 1000

_INSERT_SQL = (
    "INSERT INTO fts_entities(title, subtitle, search_text, id, badge, category, tab, hash, action, path) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_SELECT_COLS = "SELECT id, title, subtitle, badge, category, tab, hash, action, path FROM fts_entities "

Row = tuple[str, ...]

# Every request builds its own FtsSearchEngine (HTTP routes, mission packs, the MCP engine), so the
# lock and the "index is current" signature must be shared per index file, not per instance:
# otherwise each search rebuilds the index and concurrent rebuilds race on DROP/CREATE.
_REGISTRY_LOCK = threading.Lock()
_INDEX_LOCKS: dict[str, threading.Lock] = {}
_INDEX_SIGS: dict[str, tuple[float, float]] = {}


def _index_lock(key: str) -> threading.Lock:
    """Return the process-wide lock guarding the index identified by ``key``."""
    with _REGISTRY_LOCK:
        lock = _INDEX_LOCKS.get(key)
        if lock is None:
            lock = _INDEX_LOCKS[key] = threading.Lock()
        return lock


class FtsSearchEngine:
    """Thread-safe SQLite FTS5 search index over Knowledge Portal JSON artifacts."""

    def __init__(self, data_dir: Path, extra_omni_path: Path | None = None) -> None:
        self.data_dir = data_dir.resolve()
        self.extra_omni_path = extra_omni_path.resolve() if extra_omni_path else None
        self._lock = threading.Lock()
        self._db_path: Path | None = None
        self._mem_conn: sqlite3.Connection | None = None
        self._last_sig: tuple[float, float] = (-1.0, -1.0)

    def _find_omni_file(self) -> Path | None:
        """Locate omni-search-index.json (explicit path first, then the data dir and the views dir)."""
        candidates = []
        if self.extra_omni_path:
            candidates.append(self.extra_omni_path)
        candidates.extend(
            [
                self.data_dir / "omni-search-index.json",
                self.data_dir.parent / "views" / "data" / "omni-search-index.json",
            ]
        )
        for p in candidates:
            if p.exists() and p.is_file():
                return p
        return None

    def _find_graph_file(self) -> Path | None:
        """Locate graph.json next to the data dir."""
        for p in (self.data_dir / "graph.json", self.data_dir.parent / "data" / "graph.json"):
            if p.exists() and p.is_file():
                return p
        return None

    def _resolve_db_path(self) -> Path | None:
        """Pick a writable location for the SQLite file (data dir, then a temp cache), or None for in-memory."""
        if self._db_path is not None:
            return self._db_path
        preferred = self.data_dir / "omni-search.fts.sqlite"
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            test_file = self.data_dir / ".fts_write_test"
            test_file.write_text("1", encoding="utf-8")
            test_file.unlink(missing_ok=True)
            self._db_path = preferred
            return self._db_path
        except OSError:
            pass
        try:
            cache_dir = Path(tempfile.gettempdir()) / "portal_fts_cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            key = hashlib.sha256(str(self.data_dir).encode("utf-8")).hexdigest()[:12]
            self._db_path = cache_dir / f"omni-{key}.fts.sqlite"
            return self._db_path
        except OSError:
            return None

    def _open_conn(self) -> sqlite3.Connection:
        """Open a connection to the on-disk index (or the shared in-memory one)."""
        db_path = self._resolve_db_path()
        if db_path is not None:
            # timeout: another process (e.g. the MCP server) may hold the write lock during a rebuild
            return sqlite3.connect(str(db_path), timeout=30, check_same_thread=False)
        if self._mem_conn is None:
            self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
        return self._mem_conn

    def _index_key(self) -> str:
        """Identify the index this engine uses: its database file, or this instance's in-memory db."""
        db_path = self._resolve_db_path()
        return str(db_path) if db_path is not None else f"mem:{id(self)}"

    def _ensure_index(self, conn: sqlite3.Connection, key: str | None = None) -> sqlite3.Connection:
        """Bring the index behind ``conn`` up to date with the source JSON files and return it.

        Callers hold the lock of ``key``; the "up to date" signature is shared by all instances.
        """
        key = key or self._index_key()
        omni_file = self._find_omni_file()
        graph_file = self._find_graph_file()
        omni_mt = os.path.getmtime(omni_file) if omni_file else 0.0
        graph_mt = os.path.getmtime(graph_file) if graph_file else 0.0
        sig = (omni_mt, graph_mt)

        if _INDEX_SIGS.get(key) == sig and self._table_exists(conn):
            self._last_sig = sig
            return conn

        self._rebuild(conn, omni_file, graph_file)
        _INDEX_SIGS[key] = sig
        self._last_sig = sig
        return conn

    @staticmethod
    def _table_exists(conn: sqlite3.Connection) -> bool:
        """Return True when the FTS table has been created."""
        try:
            row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='fts_entities'").fetchone()
            return row is not None
        except sqlite3.Error:
            return False

    @staticmethod
    def _is_hidden(path: str) -> bool:
        """True when any path segment is dot-prefixed or ``frozen``."""
        return any(seg.startswith(".") or seg == "frozen" for seg in path.replace("\\", "/").split("/") if seg)

    @staticmethod
    def _omni_title(item: dict[str, Any], item_path: str) -> str:
        """Entity title, falling back to a title-cased file stem when it is empty or ``---``."""
        title = str(item.get("title") or item.get("name") or "").strip()
        if title and title != "---":
            return title
        fallback_src = item_path or str(item.get("subtitle") or "")
        if fallback_src:
            return Path(fallback_src).stem.replace("-", " ").replace("_", " ").title()
        return title

    @classmethod
    def _omni_row(cls, item: dict[str, Any]) -> Row | None:
        """Convert one omni-search entity into an index row (None for hidden / frozen paths)."""
        item_path = str(item.get("path") or "")
        if cls._is_hidden(item_path):
            return None
        title = cls._omni_title(item, item_path)
        text = item.get("search_text") or item.get("summary") or item.get("tags")
        return (
            title,
            str(item.get("subtitle") or ""),
            str(text or ""),
            str(item.get("id") or title),
            str(item.get("badge") or ""),
            str(item.get("category") or "item"),
            str(item.get("tab") or ""),
            str(item.get("hash") or ""),
            str(item.get("action") or ""),
            item_path,
        )

    @classmethod
    def _omni_rows(cls, omni_file: Path) -> tuple[list[Row], set[str]]:
        """Read index rows (and the titles seen) from omni-search-index.json; unreadable input yields no rows."""
        rows: list[Row] = []
        seen_titles: set[str] = set()
        try:
            raw = json.loads(omni_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("cannot read %s; skipping omni entities", omni_file, exc_info=True)
            return rows, seen_titles
        items = (
            raw.get("entities") or raw.get("items") or []
            if isinstance(raw, dict)
            else (raw if isinstance(raw, list) else [])
        )
        if not isinstance(items, list):
            return rows, seen_titles
        for item in items:
            row = cls._omni_row(item) if isinstance(item, dict) else None
            if row is None:
                continue
            rows.append(row)
            if row[0]:
                seen_titles.add(row[0])
        return rows, seen_titles

    @staticmethod
    def _graph_rows(graph_file: Path, seen_titles: set[str]) -> list[Row]:
        """Read one row per graph node whose title is not already indexed; unreadable input yields no rows."""
        rows: list[Row] = []
        try:
            gdata = json.loads(graph_file.read_text(encoding="utf-8"))
            nodes = gdata.get("nodes", [])
        except (OSError, ValueError, AttributeError):
            logger.warning("cannot read %s; skipping graph nodes", graph_file, exc_info=True)
            return rows
        if not isinstance(nodes, list):
            return rows
        for node in nodes:
            if not isinstance(node, dict):
                continue
            title = str(node.get("label") or node.get("name") or node.get("id") or "")
            if not title or title in seen_titles:
                continue
            path = str(node.get("path") or "")
            rows.append(
                (
                    title,
                    path,
                    f"{node.get('type', 'node')} {path}",
                    str(node.get("id") or title),
                    "\U0001f517",
                    str(node.get("type") or "node"),
                    "graph",
                    "",
                    "",
                    path,
                )
            )
            seen_titles.add(title)
        return rows

    @classmethod
    def _rebuild(cls, conn: sqlite3.Connection, omni_file: Path | None, graph_file: Path | None) -> None:
        """Drop and recreate the FTS table from the omni index and graph nodes, in one transaction.

        BEGIN IMMEDIATE takes SQLite's write lock up front, so another process rebuilding the same
        file waits instead of interleaving its DROP/CREATE with ours; readers keep the old table
        until COMMIT.
        """
        rows: list[Row] = []
        seen_titles: set[str] = set()
        if omni_file:
            rows, seen_titles = cls._omni_rows(omni_file)
        if graph_file:
            rows.extend(cls._graph_rows(graph_file, seen_titles))
        if conn.in_transaction:
            conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        try:
            cls._recreate_table(conn, rows)
        except BaseException:
            conn.rollback()
            raise
        conn.commit()

    @staticmethod
    def _recreate_table(conn: sqlite3.Connection, rows: list[Row]) -> None:
        """Replace the FTS table contents with ``rows`` (inside the caller's transaction)."""
        conn.execute("DROP TABLE IF EXISTS fts_entities")
        conn.execute(
            "CREATE VIRTUAL TABLE fts_entities USING fts5("
            "title, subtitle, search_text, id UNINDEXED, badge UNINDEXED, "
            "category UNINDEXED, tab UNINDEXED, hash UNINDEXED, action UNINDEXED, path UNINDEXED"
            ")"
        )
        if rows:
            conn.executemany(_INSERT_SQL, rows)

    @staticmethod
    def _build_fts_query(query: str) -> str:
        """Turn free text into an FTS5 prefix query over its first 8 alphanumeric tokens."""
        tokens = [t for t in re.findall(r"[A-Za-z0-9_]+", query) if t]
        if not tokens:
            return ""
        return " AND ".join(f'"{t}"*' for t in tokens[:8])

    @classmethod
    def _query_rows(cls, conn: sqlite3.Connection, q: str, lim: int) -> list[Any]:
        """Run the BM25 prefix query, falling back to a LIKE scan when it finds nothing."""
        fts_q = cls._build_fts_query(q)
        rows: list[Any] = []
        if fts_q:
            try:
                rows = conn.execute(
                    _SELECT_COLS + "WHERE fts_entities MATCH ? ORDER BY bm25(fts_entities) LIMIT ?", (fts_q, lim)
                ).fetchall()
            except sqlite3.Error:
                logger.debug("FTS query %r failed; falling back to LIKE", fts_q, exc_info=True)
        if not rows:
            like_q = f"%{q.lower()}%"
            try:
                rows = conn.execute(
                    _SELECT_COLS + "WHERE lower(title) LIKE ? OR lower(subtitle) LIKE ? OR lower(search_text) LIKE ? "
                    "LIMIT ?",
                    (like_q, like_q, like_q, lim),
                ).fetchall()
            except sqlite3.OperationalError:
                logger.warning("LIKE fallback rejected the query pattern", exc_info=True)
                rows = []
        return rows

    def _expand_graph(self, results: list[dict[str, Any]], lim: int) -> None:
        """Append 1-hop graph neighbours of the top results (in place) until ``lim`` results exist."""
        graph_file = self._find_graph_file()
        if graph_file is None:
            return
        try:
            g = json.loads(graph_file.read_text(encoding="utf-8"))
            edges = g.get("edges") or g.get("links") or []
        except (OSError, ValueError, AttributeError):
            logger.warning("cannot read %s; skipping graph expansion", graph_file, exc_info=True)
            return
        if not isinstance(edges, list):
            return
        seeds = {str(r.get("path") or r.get("id") or "").lower() for r in results[:3] if r.get("path") or r.get("id")}
        seen_paths = {str(r.get("path") or r.get("name") or "").lower() for r in results}
        for e in edges:
            if len(results) >= lim:
                break
            neighbor = self._neighbor(e, seeds, seen_paths) if isinstance(e, dict) else ""
            if neighbor and "frozen/" not in neighbor.lower():
                seen_paths.add(neighbor.lower())
                results.append(
                    {
                        "id": neighbor,
                        "name": Path(neighbor).name,
                        "subtitle": "1-hop graph neighbor",
                        "badge": "GRAPH",
                        "category": "graph-neighbor",
                        "tab": "reader",
                        "hash": "",
                        "action": "openFile",
                        "path": neighbor,
                        "graph_expanded": True,
                    }
                )

    @staticmethod
    def _neighbor(edge: dict[str, Any], seeds: set[str], seen_paths: set[str]) -> str:
        """Return the unseen endpoint of ``edge`` that touches a seed, or an empty string."""
        s = str(edge.get("source", "")).replace("\\", "/")
        t = str(edge.get("target", "")).replace("\\", "/")
        if s.lower() in seeds and t.lower() not in seen_paths:
            return t
        if t.lower() in seeds and s.lower() not in seen_paths:
            return s
        return ""

    def search(self, query: str, limit: int = 30, expand_graph: bool = False) -> list[dict[str, Any]]:
        """Search the index; queries longer than ``MAX_QUERY_CHARS`` are truncated. Returns result dicts."""
        q = (query or "").strip()[:MAX_QUERY_CHARS]
        if not q:
            return []
        lim = max(1, min(int(limit or 30), 50))
        key = self._index_key()
        with self._lock, _index_lock(key):
            conn = self._open_conn()
            try:
                conn = self._ensure_index(conn, key)
                rows = self._query_rows(conn, q, lim)
            finally:
                if conn is not self._mem_conn:
                    conn.close()  # an open handle blocks deleting the data dir on Windows

        results: list[dict[str, Any]] = [
            {
                "id": r[0],
                "name": r[1],
                "subtitle": r[2],
                "badge": r[3],
                "category": r[4],
                "tab": r[5],
                "hash": r[6],
                "action": r[7],
                "path": r[8],
            }
            for r in rows
        ]
        if expand_graph and results and len(results) < lim:
            self._expand_graph(results, lim)
        return results
