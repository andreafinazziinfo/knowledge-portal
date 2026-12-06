"""Optional background pre-computation of independent, CPU-bound analyzers in one forked child process.

The scan pipeline is single-process and GIL-bound, so on a multi-core machine the audit analyzers
(complexity, extended checks, semantic clones...) can be computed by a forked child while the parent
runs the earlier waves.  The parent later calls :func:`take`, which returns the child's result when
it is available and otherwise computes it inline, so outputs are identical either way.

Safety rules: fork only on POSIX, only while the process is single-threaded, never when
``KP_NO_PREFETCH`` is set; every failure (fork error, child crash, unpicklable result) silently
falls back to inline computation.
"""

from __future__ import annotations

import contextlib
import os
import pickle
import signal
import struct
import sys
import threading
from collections.abc import Callable
from typing import Any, TypeVar

T = TypeVar("T")

_HDR = struct.Struct("<Q")
_MISSING = object()


class _Child:
    """Handle on the forked worker: a pid and the read end of its result pipe."""

    def __init__(self, pid: int, fd: int, names: list[str]) -> None:
        self.pid = pid
        self.stream = os.fdopen(fd, "rb")
        self.pending = set(names)
        self.results: dict[str, Any] = {}
        self.eof = False

    def _read_one(self) -> bool:
        head = self.stream.read(_HDR.size)
        if len(head) < _HDR.size:
            self.eof = True
            return False
        (size,) = _HDR.unpack(head)
        blob = self.stream.read(size)
        if len(blob) < size:
            self.eof = True
            return False
        try:
            name, ok, payload = pickle.loads(blob)  # nosec B301  # noqa: S301
        except (pickle.UnpicklingError, EOFError, AttributeError, ImportError, IndexError, ValueError, TypeError):
            self.eof = True
            return False
        if ok:
            self.results[name] = payload
        self.pending.discard(name)
        return True

    def get(self, name: str) -> Any:
        """Block until ``name`` arrives (or the child is gone); return ``_MISSING`` when unavailable."""
        while name not in self.results and name in self.pending and not self.eof:
            self._read_one()
        return self.results.pop(name, _MISSING)

    def close(self) -> None:
        """Kill (if still running) and reap the child; close the pipe."""
        with contextlib.suppress(Exception):
            self.stream.close()
        with contextlib.suppress(OSError):
            os.kill(self.pid, signal.SIGKILL)
        with contextlib.suppress(OSError):
            os.waitpid(self.pid, 0)


_children: list[_Child] = []
_by_key: dict[str, _Child] = {}


def enabled() -> bool:
    """True when forking a background worker is safe on this platform and thread state."""
    return (
        hasattr(os, "fork")
        and sys.platform != "win32"
        and not os.environ.get("KP_NO_PREFETCH")
        and threading.active_count() == 1
    )


def start(tasks: dict[str, Callable[[], Any]]) -> bool:
    """Fork one child that runs ``tasks`` in insertion order and streams each result back. Returns False if skipped."""
    if not tasks or not enabled():
        return False
    try:
        rfd, wfd = os.pipe()
        pid = os.fork()
    except OSError:
        return False
    if pid == 0:  # child
        code = 0
        try:
            os.close(rfd)
            with os.fdopen(wfd, "wb") as out:
                for name, fn in tasks.items():
                    try:
                        msg = (name, True, fn())
                        blob = pickle.dumps(msg, protocol=pickle.HIGHEST_PROTOCOL)
                    except BaseException:  # noqa: BLE001 - parent recomputes inline and raises naturally
                        blob = pickle.dumps((name, False, None))
                    out.write(_HDR.pack(len(blob)) + blob)
                    out.flush()
        except BaseException:  # noqa: BLE001
            code = 1
        finally:
            os._exit(code)
    os.close(wfd)
    child = _Child(pid, rfd, list(tasks))
    _children.append(child)
    for name in tasks:
        _by_key[name] = child
    return True


def take(key: str, fn: Callable[[], T]) -> T:
    """Return the prefetched result for ``key`` or compute ``fn()`` inline."""
    child = _by_key.pop(key, None)
    if child is not None:
        val = child.get(key)
        if val is not _MISSING:
            return val  # type: ignore[no-any-return]
    return fn()


def shutdown() -> None:
    """Kill and reap every child; forget unclaimed results."""
    while _children:
        _children.pop().close()
    _by_key.clear()
