"""Shared ``PortalMcpEngine`` cache: one engine per (project_dir, data_dir) for all request threads.

Thread-safety: the engine is used read-only. Its only mutable state is the ``_load_json`` memo dict
(idempotent inserts of freshly parsed JSON, atomic under the GIL, worst case a file is parsed twice)
and FtsSearchEngine, which guards its sqlite connection with its own lock. Handlers never mutate
returned data. The cache is invalidated when the data directory changes (cheap fingerprint, checked
at most once per ``_ENGINE_TTL_SEC``) and explicitly after a background rebuild.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

from knowledge_portal.core.paths import portal_dir_for

_ENGINE_TTL_SEC = 1.0
_ENGINE_LOCK = threading.Lock()
_ENGINE_CACHE: dict[tuple[str, str], tuple[Any, tuple[int, int], float]] = {}


def _data_fingerprint(data_dir: Path) -> tuple[int, int]:
    """(file count, max mtime_ns) over the data dir and the optional sibling views/data dir."""
    count, newest = 0, 0
    for d in (data_dir, portal_dir_for(data_dir) / "views" / "data"):
        try:
            with os.scandir(d) as it:
                for entry in it:
                    try:
                        st = entry.stat()
                    except OSError:
                        continue
                    count += 1
                    newest = max(newest, st.st_mtime_ns)
        except OSError:
            continue
    return count, newest


def get_engine(project_dir: Path, data_dir: Path) -> Any:
    """Return the shared PortalMcpEngine for these dirs, rebuilding it if the data changed."""
    from knowledge_portal.mcp.engine import PortalMcpEngine

    key = (str(project_dir), str(data_dir))
    now = time.monotonic()
    with _ENGINE_LOCK:
        hit = _ENGINE_CACHE.get(key)
        if hit is not None and now - hit[2] < _ENGINE_TTL_SEC:
            return hit[0]
        fp = _data_fingerprint(data_dir)
        if hit is not None and hit[1] == fp:
            _ENGINE_CACHE[key] = (hit[0], fp, now)
            return hit[0]
        eng = PortalMcpEngine(project_dir, data_dir)
        _ENGINE_CACHE[key] = (eng, fp, now)
        return eng


def invalidate_engine_cache() -> None:
    """Drop every cached engine (called after a background rebuild)."""
    with _ENGINE_LOCK:
        _ENGINE_CACHE.clear()


def _engine(h: Any) -> Any:
    """The shared engine for the dirs configured on request handler ``h``."""
    return get_engine(h.project_dir, h._data_dir())
