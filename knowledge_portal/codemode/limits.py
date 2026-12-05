"""Resource limits, size checks and environment-driven settings for Code Mode."""

from __future__ import annotations

import math
import os
from typing import Any

from knowledge_portal.codemode.errors import CodeModeLimitError

MAX_STEPS = 5000


MAX_OUTPUT_BYTES = 32_768


MAX_CODE_BYTES = 8_192


MAX_RANGE = 10_000


MAX_STR_LEN = 1_000_000


MAX_COLLECTION_LEN = 100_000


MAX_INT_BITS = 256


DEFAULT_TIMEOUT_S = 5.0


DEFAULT_MAX_MEM_MB = 512


_TIMEOUT_MARGIN_S = 1.0


_SEQ_TYPES = (str, bytes, list, tuple)


_COLLECTION_TYPES = (list, tuple, set, frozenset, dict)


def _seq_cap(value: Any) -> int:
    """Maximum allowed length for the sequence type of ``value``."""
    return MAX_STR_LEN if isinstance(value, (str, bytes)) else MAX_COLLECTION_LEN


def _check_value(value: Any) -> Any:
    """Raise CodeModeLimitError if `value` is oversized; otherwise return it."""
    if isinstance(value, (str, bytes)):
        if len(value) > MAX_STR_LEN:
            raise CodeModeLimitError(f"String/bytes result exceeds {MAX_STR_LEN} characters")
    elif isinstance(value, _COLLECTION_TYPES):
        if len(value) > MAX_COLLECTION_LEN:
            raise CodeModeLimitError(f"Collection result exceeds {MAX_COLLECTION_LEN} items")
    elif isinstance(value, int) and not isinstance(value, bool) and value.bit_length() > MAX_INT_BITS:
        raise CodeModeLimitError(f"Integer result exceeds {MAX_INT_BITS} bits")
    return value


def _consume(iterable: Any, cap: int = MAX_COLLECTION_LEN) -> list[Any]:
    """Materialise an iterable, raising CodeModeLimitError past `cap` items."""
    try:
        if len(iterable) > cap:
            raise CodeModeLimitError(f"Iterable exceeds {cap} items")
    except TypeError:
        pass
    out: list[Any] = []
    for item in iterable:
        out.append(item)
        if len(out) > cap:
            raise CodeModeLimitError(f"Iterable exceeds {cap} items")
    return out


def _env_float(name: str, default: float) -> float:
    """Positive float from the environment, else ``default``."""
    try:
        value = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def _env_int(name: str, default: int) -> int:
    """Positive int from the environment, else ``default``."""
    try:
        value = int(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def _current_vm_bytes() -> int:
    """Current virtual memory size of this process in bytes (0 if unknown)."""
    try:
        with open("/proc/self/statm", encoding="ascii") as fh:
            pages = int(fh.read().split()[0])
        return pages * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return 0


def _apply_limits(mem_mb: float, timeout_s: float) -> None:
    """Per-execution RLIMIT_AS / RLIMIT_CPU relative to the worker's current usage (POSIX only)."""
    try:
        import resource
    except ImportError:  # Windows: only the parent's wall-clock timeout applies
        return
    limit = int(_current_vm_bytes() + mem_mb * 1024 * 1024)
    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    if hard != resource.RLIM_INFINITY:
        limit = min(limit, hard)
    if _current_vm_bytes():
        resource.setrlimit(resource.RLIMIT_AS, (limit, hard))
    ru = resource.getrusage(resource.RUSAGE_SELF)
    cpu = int(ru.ru_utime + ru.ru_stime) + max(1, math.ceil(timeout_s))
    _, cpu_hard = resource.getrlimit(resource.RLIMIT_CPU)
    if cpu_hard != resource.RLIM_INFINITY:
        cpu = min(cpu, cpu_hard)
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu_hard))
