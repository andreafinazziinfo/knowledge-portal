"""Knowledge Portal — Cloudflare-Style Code Mode Read-Only AST Sandbox (ADR-069; deprecated facade).

The implementation lives in the :mod:`knowledge_portal.codemode` package (``isolation.execute_codemode`` is the
entry point). Every historical name of this module is still importable but emits a ``DeprecationWarning``
(removal in 2.0): import it from the ``knowledge_portal.codemode.*`` module that owns it.
"""

from __future__ import annotations

from knowledge_portal.core.facade import install_deprecated_facade

_FORWARD: dict[str, tuple[str, ...]] = {
    "knowledge_portal.codemode": (
        "errors",
        "evaluator",
        "inline",
        "isolation",
        "limits",
        "operators",
        "pool",
        "safe_builtins",
        "sdk",
        "sdk_reference",
    ),
    "knowledge_portal.codemode.errors": ("CodeModeLimitError", "CodeModeSecurityError"),
    "knowledge_portal.codemode.evaluator": ("_SafeAstEvaluator",),
    "knowledge_portal.codemode.inline": ("_run_inline",),
    "knowledge_portal.codemode.isolation": (
        "_child_main",
        "_data_fingerprint",
        "_engine_is_rebuildable",
        "_inline_forced",
        "_process_isolation_available",
        "_run_in_pool",
        "_run_in_process",
        "_unpack_payload",
        "execute_codemode",
    ),
    "knowledge_portal.codemode.limits": (
        "DEFAULT_MAX_MEM_MB",
        "DEFAULT_TIMEOUT_S",
        "MAX_CODE_BYTES",
        "MAX_COLLECTION_LEN",
        "MAX_INT_BITS",
        "MAX_OUTPUT_BYTES",
        "MAX_RANGE",
        "MAX_STEPS",
        "MAX_STR_LEN",
        "_COLLECTION_TYPES",
        "_SEQ_TYPES",
        "_TIMEOUT_MARGIN_S",
        "_apply_limits",
        "_check_value",
        "_consume",
        "_current_vm_bytes",
        "_env_float",
        "_env_int",
        "_seq_cap",
    ),
    "knowledge_portal.codemode.operators": (
        "_BIN_OPS",
        "_CMP_OPS",
        "_SAFE_DICT_METHODS",
        "_SAFE_LIST_METHODS",
        "_SAFE_STR_METHODS",
        "_UNARY_OPS",
    ),
    "knowledge_portal.codemode.pool": (
        "DEFAULT_RECYCLE_AFTER",
        "_ACQUIRE_TIMEOUT_MARGIN_S",
        "_POOL",
        "_POOL_LOCK",
        "_WORKER_START_TIMEOUT_S",
        "_Worker",
        "_WorkerPool",
        "_get_pool",
        "_pool_start_method",
        "_worker_execute",
        "_worker_main",
        "pool_status",
        "shutdown_pool",
    ),
    "knowledge_portal.codemode.safe_builtins": (
        "_minmax",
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
    ),
    "knowledge_portal.codemode.sdk": ("PortalReadOnlySDK",),
    "knowledge_portal.codemode.sdk_reference": ("get_codemode_sdk_reference",),
}

_ALIASES: dict[str, str] = {}

install_deprecated_facade(__name__, _FORWARD, _ALIASES, public=())
