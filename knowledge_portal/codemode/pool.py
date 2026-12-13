"""Long-lived worker-process pool (forkserver / spawn) used for isolated Code Mode execution."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import threading
import time
from pathlib import Path
from typing import Any

from knowledge_portal.codemode.errors import CodeModeLimitError, CodeModeSecurityError
from knowledge_portal.codemode.inline import _run_inline
from knowledge_portal.codemode.limits import _TIMEOUT_MARGIN_S, _apply_limits, _env_int


DEFAULT_RECYCLE_AFTER = 200


_WORKER_START_TIMEOUT_S = 15.0


_ACQUIRE_TIMEOUT_MARGIN_S = 5.0


def _worker_execute(req: dict[str, Any], engines: dict[tuple[str, str], tuple[Any, Any]]) -> dict[str, Any]:
    """Run one request inside a worker, mapping every outcome to a JSON-safe payload."""
    try:
        from knowledge_portal.mcp.engine import PortalMcpEngine

        project_dir, data_dir = str(req["project_dir"]), str(req["data_dir"])
        cached = engines.get((project_dir, data_dir))
        if cached is None or cached[1] != req["fp"]:
            engines[(project_dir, data_dir)] = (
                PortalMcpEngine(Path(project_dir), Path(data_dir), portal_url=str(req["portal_url"])),
                req["fp"],
            )
        engine = engines[(project_dir, data_dir)][0]
        _apply_limits(float(req["mem_mb"]), float(req["timeout_s"]))
        return {"t": "ok", "v": _run_inline(engine, str(req["code"]), int(req["max_steps"]))}
    except CodeModeSecurityError as exc:
        return {"t": "security", "v": str(exc)}
    except CodeModeLimitError as exc:
        return {"t": "limit", "v": str(exc)}
    except MemoryError:
        return {"t": "limit", "v": "Code Mode memory limit exceeded"}
    except BaseException as exc:  # noqa: BLE001 - everything must cross the pipe
        return {"t": "error", "v": f"{type(exc).__name__}: {exc}"}


def _is_cpu_limit_exit(exitcode: int | None) -> bool:
    """True when a worker died from SIGXCPU (RLIMIT_CPU); False where that signal does not exist (Windows)."""
    sigxcpu = getattr(signal, "SIGXCPU", None)
    return sigxcpu is not None and exitcode == -int(sigxcpu)


def _worker_main(conn: Any) -> None:
    """Worker loop: one JSON request in, one JSON payload out; exits on limit breach (recycled)."""
    with contextlib.suppress(ValueError, OSError):
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # the parent decides when workers stop
    engines: dict[tuple[str, str], tuple[Any, Any]] = {}
    try:
        conn.send_bytes(b"ready")
        while True:
            try:
                raw = conn.recv_bytes()
            except (EOFError, OSError):
                return
            if raw == b"stop":
                return
            payload = _worker_execute(json.loads(raw.decode("utf-8")), engines)
            try:
                conn.send_bytes(json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"))
            except (OSError, ValueError):
                return
            if payload["t"] in ("limit", "error"):
                return  # limit breach / unexpected failure: let the parent replace this worker
    finally:
        os._exit(0)


class _Worker:
    """One pooled worker process and its pipe."""

    def __init__(self, proc: Any, conn: Any) -> None:
        self.proc, self.conn, self.uses = proc, conn, 0

    @property
    def pid(self) -> int | None:
        """Process id of the worker."""
        return self.proc.pid  # type: ignore[no-any-return]

    def alive(self) -> bool:
        """True while the worker process runs."""
        return bool(self.proc.is_alive())

    def kill(self) -> None:
        """Kill the worker and close its pipe."""
        try:
            self.proc.kill()
            self.proc.join(2)
        except (OSError, ValueError, AttributeError):
            pass
        with contextlib.suppress(OSError):
            self.conn.close()

    def stop(self) -> None:
        """Ask the worker to exit, then kill it."""
        try:
            self.conn.send_bytes(b"stop")
            self.proc.join(1)
        except (OSError, ValueError):
            pass
        self.kill()


def _pool_start_method() -> str:
    """``forkserver`` where available (never fork from the threaded server), else ``spawn``."""
    import multiprocessing

    methods = multiprocessing.get_all_start_methods()
    if os.name != "nt" and "forkserver" in methods:
        return "forkserver"
    return "spawn"


class _WorkerPool:
    """Bounded pool of long-lived worker processes with recycling and a wall-clock timeout."""

    def __init__(self, size: int, recycle_after: int, method: str) -> None:
        import multiprocessing

        self.size, self.recycle_after, self.method = size, recycle_after, method
        self._ctx: Any = multiprocessing.get_context(method)
        if method == "forkserver":
            with contextlib.suppress(AttributeError, ValueError):
                self._ctx.set_forkserver_preload(["knowledge_portal.codemode.isolation", "knowledge_portal.mcp.engine"])
        self._cond = threading.Condition()
        self._idle: list[_Worker] = []
        self._total = 0
        self._closed = False
        self.started = 0  # workers ever spawned (observability / tests)

    def key(self) -> tuple[int, int, str]:
        """Configuration key; a change replaces the pool."""
        return (self.size, self.recycle_after, self.method)

    def _spawn(self) -> _Worker | None:
        """Start one worker and wait for its ready message; None on failure."""
        parent_conn, child_conn = self._ctx.Pipe(duplex=True)
        proc = self._ctx.Process(target=_worker_main, args=(child_conn,), daemon=True)
        try:
            proc.start()
        except (OSError, RuntimeError, ValueError):
            parent_conn.close()
            child_conn.close()
            return None
        child_conn.close()
        worker = _Worker(proc, parent_conn)
        try:
            if not parent_conn.poll(_WORKER_START_TIMEOUT_S) or parent_conn.recv_bytes() != b"ready":
                raise OSError("worker did not become ready")
        except (EOFError, OSError):
            worker.kill()
            return None
        self.started += 1
        return worker

    def _acquire(self, wait_s: float) -> _Worker | None:
        """Take an idle worker or start one, waiting up to ``wait_s`` for capacity."""
        deadline = time.monotonic() + wait_s
        with self._cond:
            while True:
                if self._closed:
                    return None
                while self._idle:
                    w = self._idle.pop()
                    if w.alive():
                        return w
                    w.kill()
                    self._total -= 1
                if self._total < self.size:
                    self._total += 1
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CodeModeLimitError("Code Mode is busy; try again shortly")
                self._cond.wait(remaining)
        worker = self._spawn()
        if worker is None:
            with self._cond:
                self._total -= 1
                self._cond.notify()
        return worker

    def _release(self, worker: _Worker, reusable: bool) -> None:
        """Return a worker to the pool, or kill it when it is not reusable or is due for recycling."""
        with self._cond:
            if reusable and not self._closed and worker.alive() and worker.uses < self.recycle_after:
                self._idle.append(worker)
            else:
                worker.kill()
                self._total -= 1
            self._cond.notify()

    def run(self, req: dict[str, Any], timeout_s: float) -> dict[str, Any] | None:
        """Execute on a pooled worker. Returns the raw payload, or None if no worker can be started."""
        worker = self._acquire(timeout_s + _TIMEOUT_MARGIN_S + _ACQUIRE_TIMEOUT_MARGIN_S)
        if worker is None:
            return None
        reusable = False
        try:
            worker.uses += 1
            try:
                worker.conn.send_bytes(json.dumps(req).encode("utf-8"))
                if not worker.conn.poll(timeout_s + _TIMEOUT_MARGIN_S):
                    raise CodeModeLimitError("Code Mode execution timed out")  # worker killed in finally
                raw = worker.conn.recv_bytes()
            except (EOFError, OSError):
                worker.proc.join(2)
                if _is_cpu_limit_exit(worker.proc.exitcode):
                    raise CodeModeLimitError("Code Mode execution timed out") from None
                raise CodeModeLimitError(
                    f"Code Mode worker terminated unexpectedly (exit code {worker.proc.exitcode})"
                ) from None
            payload: dict[str, Any] = json.loads(raw.decode("utf-8"))
            reusable = payload.get("t") in ("ok", "security")
            return payload
        finally:
            self._release(worker, reusable)

    def status(self) -> dict[str, Any]:
        """Snapshot of idle workers and counters."""
        with self._cond:
            return {
                "method": self.method,
                "size": self.size,
                "recycle_after": self.recycle_after,
                "workers": [{"pid": w.pid, "uses": w.uses} for w in self._idle],
                "total": self._total,
                "started": self.started,
            }

    def close(self) -> None:
        """Close the pool and stop idle workers."""
        with self._cond:
            self._closed = True
            idle, self._idle = self._idle, []
            self._total -= len(idle)
            self._cond.notify_all()
        for w in idle:
            w.stop()


_POOL: _WorkerPool | None = None


_POOL_LOCK = threading.Lock()


def _get_pool() -> _WorkerPool:
    """The process-wide pool for the current environment settings (recreated when they change)."""
    global _POOL  # noqa: PLW0603
    size = _env_int("PORTAL_CODEMODE_WORKERS", max(1, min(4, os.cpu_count() or 1)))
    recycle = _env_int("PORTAL_CODEMODE_RECYCLE_AFTER", DEFAULT_RECYCLE_AFTER)
    method = _pool_start_method()
    with _POOL_LOCK:
        pool = _POOL
        if pool is None or pool.key() != (size, recycle, method):
            if pool is not None:
                pool.close()
            pool = _POOL = _WorkerPool(size, recycle, method)
        return pool


def shutdown_pool() -> None:
    """Stop all pooled workers (graceful shutdown / tests). The pool restarts lazily on next use."""
    global _POOL
    with _POOL_LOCK:
        pool, _POOL = _POOL, None
    if pool is not None:
        pool.close()


def pool_status() -> dict[str, Any] | None:
    """Idle-worker pids / use counts of the current pool, or None if it was never started."""
    with _POOL_LOCK:
        pool = _POOL
    return pool.status() if pool is not None else None
