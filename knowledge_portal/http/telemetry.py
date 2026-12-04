"""Host telemetry and live-status routes: /api/telemetry, /api/live-status, /api/meta/head."""

from __future__ import annotations

import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from knowledge_portal.core.log import get_logger

if TYPE_CHECKING:
    from knowledge_portal.http.handler import PortalRequestHandler

_log = get_logger(__name__)
_SERVER_START_TIME = time.time()
_PREV_CPU_SAMPLE: tuple[int, int] | None = None


def mark_server_start() -> None:
    """Record 'now' as the server start time (uptime origin)."""
    global _SERVER_START_TIME  # noqa: PLW0603
    _SERVER_START_TIME = time.time()


def _sample_cpu_pct() -> float:
    """CPU busy percentage since the previous call (0.0 on first call or without /proc/stat)."""
    global _PREV_CPU_SAMPLE  # noqa: PLW0603
    cpu_pct = 0.0
    try:
        with open("/proc/stat", encoding="utf-8") as f:
            parts = [int(x) for x in f.readline().split()[1:8]]
        idle = parts[3] + parts[4]
        total = sum(parts)
        if _PREV_CPU_SAMPLE is not None:
            prev_idle, prev_total = _PREV_CPU_SAMPLE
            dt = total - prev_total
            di = idle - prev_idle
            if dt > 0:
                cpu_pct = round(100.0 * (1.0 - di / dt), 1)
        _PREV_CPU_SAMPLE = (idle, total)
    except (OSError, ValueError, IndexError):
        _log.debug("cpu sample unavailable", exc_info=True)
    return cpu_pct


def _disk_stats(path: Path) -> tuple[float, float]:
    """(used percent, free GiB) of the filesystem holding ``path``; zeros when unavailable."""
    try:
        du = shutil.disk_usage(str(path))
    except OSError:
        _log.debug("disk usage unavailable", exc_info=True)
        return 0.0, 0.0
    if du.total <= 0:
        return 0.0, 0.0
    return round(100.0 * du.used / du.total, 1), round(du.free / (1024**3), 1)


def _mem_stats() -> tuple[int, int, float]:
    """(total MiB, used MiB, used percent) from /proc/meminfo; zeros when unavailable."""
    try:
        info: dict[str, int] = {}
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k.strip()] = int(v.strip().split()[0])
    except (OSError, ValueError, IndexError):
        _log.debug("memory info unavailable", exc_info=True)
        return 0, 0, 0.0
    tk = info.get("MemTotal", 0)
    ak = info.get("MemAvailable", info.get("MemFree", 0))
    if tk <= 0:
        return 0, 0, 0.0
    return round(tk / 1024), round((tk - ak) / 1024), round(100.0 * (tk - ak) / tk, 1)


def _api_telemetry(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/telemetry: host CPU/memory/disk/uptime plus rebuild status."""
    disk_pct, disk_free_gb = _disk_stats(h.project_dir)
    mem_total_mb, mem_used_mb, mem_pct = _mem_stats()
    h.send_json(
        {
            "timestamp": time.time(),
            "mode": "standalone",
            "host": {
                "cpu_pct": _sample_cpu_pct(),
                "mem_pct": mem_pct,
                "mem_used_mb": mem_used_mb,
                "mem_total_mb": mem_total_mb,
                "disk_pct": disk_pct,
                "disk_free_gb": disk_free_gb,
                "uptime_sec": int(time.time() - _SERVER_START_TIME),
            },
            "watcher": {"active": False, "last_sync": 0.0, "domains": {}},
            "rebuild": dict(h._rebuild_state),
            "scan": {"ast_scan": "Static", "llm_scan": "Static"},
            "backend": {"reachable": False},
        }
    )


def _api_rebuild_status(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/rebuild/status: the shared rebuild progress record."""
    h.send_json(h._rebuild_state)


def _api_meta_head(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/meta/head: git head/branch and server time only."""
    _live_status(h, head_only=True)


def _api_live_status(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/live-status: git head/branch plus per-domain data freshness."""
    _live_status(h, head_only=False)


def _mtime(path: Path) -> float | None:
    """Modification time rounded to milliseconds, or None when the file cannot be stat'ed."""
    try:
        return round(path.stat().st_mtime, 3)
    except OSError:
        _log.debug("cannot stat %s", path, exc_info=True)
        return None


def _live_status(h: PortalRequestHandler, head_only: bool) -> None:
    """Shared body of the live-status and meta-head routes."""
    from knowledge_portal.core.freshness import get_git_branch, get_git_head_sha

    git_sha = get_git_head_sha(h.project_dir, use_cache=True, ttl_sec=10.0)
    git_branch = get_git_branch(h.project_dir, use_cache=True, ttl_sec=10.0)
    server_time = datetime.now(timezone.utc).isoformat()
    if head_only:
        h.send_json({"git_head_sha": git_sha, "git_branch": git_branch, "server_time": server_time})
        return
    data_dir = h._data_dir()
    domains: dict[str, float] = {}
    if data_dir.is_dir():
        for jf in sorted(data_dir.glob("*.json")):
            mtime = _mtime(jf)
            if mtime is not None:
                domains[jf.stem] = mtime
    last_sync = max(domains.values()) if domains else 0.0
    h.send_json(
        {
            "active": False,
            "git_head_sha": git_sha,
            "git_branch": git_branch,
            "server_time": server_time,
            "last_sync": last_sync,
            "domains": domains,
        }
    )
