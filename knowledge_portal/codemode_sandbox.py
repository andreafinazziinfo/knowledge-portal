"""
Knowledge Portal — Cloudflare-Style Code Mode Read-Only AST Sandbox (ADR-069).
Evaluates multi-step Python query pipelines against a read-only `portal` SDK
without using eval()/exec(), without imports, without I/O, and without access
to private/dunder attributes. 100% Python stdlib zero-dependency.

Isolation (reported as `"isolation"` in every response):

* ``"pool"``    - a small pool of long-lived worker processes started with the
  ``forkserver`` start method (``spawn`` on Windows / where forkserver is missing), so no
  fork ever happens from the multithreaded HTTP server. Workers rebuild the engine from
  ``project_dir`` / ``data_dir`` (cached per worker), apply RLIMIT_AS / RLIMIT_CPU per
  execution (POSIX) and are recycled after ``PORTAL_CODEMODE_RECYCLE_AFTER`` executions or
  on any limit breach. The parent enforces the wall-clock timeout (kill + replace).
* ``"process"`` - one forked, rlimit-constrained child per execution. Only used for engine
  objects a worker cannot rebuild (anything but ``PortalMcpEngine``, e.g. embedders/tests).
* ``"inline"``  - in-interpreter limits only (``PORTAL_CODEMODE_ISOLATION=inline`` or no
  process isolation available).
"""

from __future__ import annotations

from knowledge_portal.codemode import (
    errors,
    evaluator,
    inline,
    isolation,
    limits,
    operators,
    pool,
    safe_builtins,
    sdk,
    sdk_reference,
)
from knowledge_portal.codemode.errors import CodeModeLimitError, CodeModeSecurityError
from knowledge_portal.codemode.evaluator import _SafeAstEvaluator
from knowledge_portal.codemode.inline import _run_inline
from knowledge_portal.codemode.isolation import (
    _child_main,
    _data_fingerprint,
    _engine_is_rebuildable,
    _inline_forced,
    _process_isolation_available,
    _run_in_pool,
    _run_in_process,
    _unpack_payload,
    execute_codemode,
)
from knowledge_portal.codemode.limits import (
    _COLLECTION_TYPES,
    _SEQ_TYPES,
    _TIMEOUT_MARGIN_S,
    DEFAULT_MAX_MEM_MB,
    DEFAULT_TIMEOUT_S,
    MAX_CODE_BYTES,
    MAX_COLLECTION_LEN,
    MAX_INT_BITS,
    MAX_OUTPUT_BYTES,
    MAX_RANGE,
    MAX_STEPS,
    MAX_STR_LEN,
    _apply_limits,
    _check_value,
    _consume,
    _current_vm_bytes,
    _env_float,
    _env_int,
    _seq_cap,
)
from knowledge_portal.codemode.operators import (
    _BIN_OPS,
    _CMP_OPS,
    _SAFE_DICT_METHODS,
    _SAFE_LIST_METHODS,
    _SAFE_STR_METHODS,
    _UNARY_OPS,
)
from knowledge_portal.codemode.pool import (
    _ACQUIRE_TIMEOUT_MARGIN_S,
    _POOL_LOCK,
    _WORKER_START_TIMEOUT_S,
    DEFAULT_RECYCLE_AFTER,
    _get_pool,
    _pool_start_method,
    _worker_execute,
    _worker_main,
    _Worker,
    _WorkerPool,
    pool_status,
    shutdown_pool,
)
from knowledge_portal.codemode.safe_builtins import (
    _minmax,
    _safe_all,
    _safe_any,
    _safe_dict,
    _safe_enumerate,
    _safe_list,
    _safe_range,
    _safe_set,
    _safe_sum,
    _safe_tuple,
    _safe_zip,
)
from knowledge_portal.codemode.sdk import PortalReadOnlySDK
from knowledge_portal.codemode.sdk_reference import get_codemode_sdk_reference
from knowledge_portal.core.facade import install_forwarding

__all__ = [
    "DEFAULT_MAX_MEM_MB",
    "DEFAULT_RECYCLE_AFTER",
    "DEFAULT_TIMEOUT_S",
    "MAX_CODE_BYTES",
    "MAX_COLLECTION_LEN",
    "MAX_INT_BITS",
    "MAX_OUTPUT_BYTES",
    "MAX_RANGE",
    "MAX_STEPS",
    "MAX_STR_LEN",
    "_ACQUIRE_TIMEOUT_MARGIN_S",
    "_BIN_OPS",
    "_CMP_OPS",
    "_COLLECTION_TYPES",
    "_POOL_LOCK",
    "_SAFE_DICT_METHODS",
    "_SAFE_LIST_METHODS",
    "_SAFE_STR_METHODS",
    "_SEQ_TYPES",
    "_TIMEOUT_MARGIN_S",
    "_UNARY_OPS",
    "_WORKER_START_TIMEOUT_S",
    "CodeModeLimitError",
    "CodeModeSecurityError",
    "PortalReadOnlySDK",
    "_SafeAstEvaluator",
    "_Worker",
    "_WorkerPool",
    "_apply_limits",
    "_check_value",
    "_child_main",
    "_consume",
    "_current_vm_bytes",
    "_data_fingerprint",
    "_engine_is_rebuildable",
    "_env_float",
    "_env_int",
    "_get_pool",
    "_inline_forced",
    "_minmax",
    "_pool_start_method",
    "_process_isolation_available",
    "_run_in_pool",
    "_run_in_process",
    "_run_inline",
    "_safe_all",
    "_safe_any",
    "_safe_dict",
    "_safe_enumerate",
    "_safe_list",
    "_safe_range",
    "_safe_set",
    "_safe_sum",
    "_safe_tuple",
    "_safe_zip",
    "_seq_cap",
    "_unpack_payload",
    "_worker_execute",
    "_worker_main",
    "execute_codemode",
    "get_codemode_sdk_reference",
    "pool_status",
    "shutdown_pool",
]

_IMPLEMENTATION_MODULES = (
    errors,
    evaluator,
    inline,
    isolation,
    limits,
    operators,
    pool,
    safe_builtins,
    sdk,
    sdk_reference,
)
install_forwarding(__name__, _IMPLEMENTATION_MODULES)


def __getattr__(name: str) -> object:
    """Expose the live ``_POOL`` of the pool module (it is rebound there, so a copy would go stale)."""
    if name == "_POOL":
        return pool._POOL
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
