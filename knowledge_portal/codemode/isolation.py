"""Isolation selection and execution: pool, forked per-call process, or inline."""

from __future__ import annotations

import contextlib
import json
import math
import os
import warnings
from pathlib import Path
from typing import Any

from knowledge_portal.codemode.errors import CodeModeLimitError, CodeModeSecurityError
from knowledge_portal.codemode.inline import _run_inline
from knowledge_portal.codemode.limits import (
    _TIMEOUT_MARGIN_S,
    DEFAULT_MAX_MEM_MB,
    DEFAULT_TIMEOUT_S,
    MAX_STEPS,
    _current_vm_bytes,
    _env_float,
)
from knowledge_portal.codemode.pool import _get_pool, _is_cpu_limit_exit


def _data_fingerprint(data_dir: Path) -> list[int]:
    """(file count, newest mtime_ns) over the data dir and the optional sibling views/data dir."""
    count, newest = 0, 0
    for d in (data_dir, data_dir.parent / "views" / "data"):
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
    return [count, newest]


def _child_main(conn: Any, engine: Any, code: str, max_steps: int, mem_mb: float, timeout_s: float) -> None:
    """Entry point of the forked per-call child: apply rlimits, run inline, send one JSON payload, exit."""
    payload: dict[str, Any]
    try:
        import resource

        # RLIMIT_AS counts the whole (inherited) address space, so allow `mem_mb` on top of it.
        # Where the current size is unknown (no /proc: macOS) an absolute cap would be far below the
        # interpreter's own footprint, so only the CPU limit applies there.
        if _current_vm_bytes():
            limit = int(_current_vm_bytes() + mem_mb * 1024 * 1024)
            _, hard = resource.getrlimit(resource.RLIMIT_AS)
            if hard != resource.RLIM_INFINITY:
                limit = min(limit, hard)
            resource.setrlimit(resource.RLIMIT_AS, (limit, hard))
        cpu = max(1, math.ceil(timeout_s))
        _, cpu_hard = resource.getrlimit(resource.RLIMIT_CPU)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu_hard if cpu_hard != resource.RLIM_INFINITY else cpu + 1))
        payload = {"t": "ok", "v": _run_inline(engine, code, max_steps)}
    except CodeModeSecurityError as exc:
        payload = {"t": "security", "v": str(exc)}
    except CodeModeLimitError as exc:
        payload = {"t": "limit", "v": str(exc)}
    except MemoryError:
        payload = {"t": "limit", "v": "Code Mode memory limit exceeded"}
    except BaseException as exc:  # noqa: BLE001 - everything must cross the pipe
        payload = {"t": "error", "v": f"{type(exc).__name__}: {exc}"}
    try:
        with contextlib.suppress(BaseException):  # the child is about to _exit: nothing useful left to do on failure
            conn.send_bytes(json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"))
    finally:
        os._exit(0)


def _engine_is_rebuildable(engine: Any) -> bool:
    """True when pool workers can rebuild this engine from its directories (plain PortalMcpEngine only)."""
    try:
        from knowledge_portal.mcp_server import PortalMcpEngine
    except ImportError:  # pragma: no cover
        return False
    return type(engine) is PortalMcpEngine


def _unpack_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Turn a worker/child payload into a result dict or the matching exception."""
    kind, value = payload["t"], payload["v"]
    if kind == "ok":
        return dict(value)
    if kind == "security":
        raise CodeModeSecurityError(value)
    if kind == "limit":
        raise CodeModeLimitError(value)
    raise RuntimeError(value)


def _run_in_pool(engine: Any, code: str, max_steps: int) -> dict[str, Any] | None:
    """Run on a pooled worker; None when no worker can be started."""
    timeout_s = _env_float("PORTAL_CODEMODE_TIMEOUT_S", DEFAULT_TIMEOUT_S)
    req = {
        "code": code,
        "max_steps": max_steps,
        "mem_mb": _env_float("PORTAL_CODEMODE_MAX_MEM_MB", DEFAULT_MAX_MEM_MB),
        "timeout_s": timeout_s,
        "project_dir": str(engine.project_dir),
        "data_dir": str(engine.data_dir),
        "portal_url": str(engine.portal_url),
        "fp": _data_fingerprint(Path(engine.data_dir)),
    }
    payload = _get_pool().run(req, timeout_s)
    if payload is None:
        return None
    return _unpack_payload(payload)


def _inline_forced() -> bool:
    """True when PORTAL_CODEMODE_ISOLATION=inline."""
    return os.environ.get("PORTAL_CODEMODE_ISOLATION", "").strip().lower() == "inline"


def _process_isolation_available() -> bool:
    """True when a forked, rlimit-constrained child can be used."""
    if _inline_forced():
        return False
    try:
        import multiprocessing
        import resource  # noqa: F401

        multiprocessing.get_context("fork")
    except (ImportError, ValueError):
        return False
    return True


def _run_in_process(engine: Any, code: str, max_steps: int) -> dict[str, Any] | None:
    """Run in a forked, resource-limited child. Returns None if a child cannot be started."""
    import multiprocessing

    timeout_s = _env_float("PORTAL_CODEMODE_TIMEOUT_S", DEFAULT_TIMEOUT_S)
    mem_mb = _env_float("PORTAL_CODEMODE_MAX_MEM_MB", DEFAULT_MAX_MEM_MB)
    ctx = multiprocessing.get_context("fork")
    parent_conn, child_conn = ctx.Pipe(duplex=False)
    proc = ctx.Process(
        target=_child_main,
        args=(child_conn, engine, code, max_steps, mem_mb, timeout_s),
        daemon=True,
    )
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            proc.start()
    except (OSError, RuntimeError):
        parent_conn.close()
        child_conn.close()
        return None
    child_conn.close()
    try:
        raw: bytes | None = None
        if parent_conn.poll(timeout_s + _TIMEOUT_MARGIN_S):
            try:
                raw = parent_conn.recv_bytes()
            except (EOFError, OSError):
                raw = None
        else:
            proc.kill()
            proc.join(2)
            raise CodeModeLimitError("Code Mode execution timed out")
        proc.join(2)
        if proc.is_alive():
            proc.kill()
            proc.join(2)
        if raw is None:
            if _is_cpu_limit_exit(proc.exitcode):
                raise CodeModeLimitError("Code Mode execution timed out")
            raise CodeModeLimitError(f"Code Mode worker terminated unexpectedly (exit code {proc.exitcode})")
    finally:
        parent_conn.close()
        if proc.is_alive():
            proc.kill()
            proc.join(2)

    return _unpack_payload(json.loads(raw.decode("utf-8")))


def execute_codemode(engine: Any, code: str, max_steps: int = MAX_STEPS) -> dict[str, Any]:
    """Execute a read-only Code Mode pipeline and return a JSON-safe response.

    Order of preference: worker pool (`"isolation": "pool"`, for `PortalMcpEngine`), a forked
    per-call child for engines a worker cannot rebuild (`"process"`), then inline with
    in-interpreter limits only (`"inline"`; also forced by PORTAL_CODEMODE_ISOLATION=inline).
    """
    # Validate before choosing an isolation mode: every path must reject the same inputs.
    if not isinstance(code, str) or not code.strip():
        raise CodeModeSecurityError("Empty code snippet")
    if not _inline_forced():
        if _engine_is_rebuildable(engine):
            out = _run_in_pool(engine, code, max_steps)
            if out is not None:
                out["isolation"] = "pool"
                return out
        if _process_isolation_available():
            out = _run_in_process(engine, code, max_steps)
            if out is not None:
                out["isolation"] = "process"
                return out
    out = _run_inline(engine, code, max_steps)
    out["isolation"] = "inline"
    return out
