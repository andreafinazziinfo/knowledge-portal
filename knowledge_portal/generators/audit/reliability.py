"""Python AST reliability/SRE/API/DB checks (ADR-075 Health Engine 4.0 per-file scan).

The rule tables live in ``reliability_rules`` and the visitor in ``reliability_scan``; this module keeps the
historical import surface (``_scan_python_ast_v4`` plus every constant/helper) stable.
"""

from __future__ import annotations

from knowledge_portal.core import astcache
from collections import Counter
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.generators.audit.reliability_checks import collect_routers, scan_test_smells
from knowledge_portal.generators.audit.reliability_rules import (
    _ASYNC_BLOCKING_OS,
    _ASYNC_BLOCKING_PATH_METHODS,
    _ASYNC_BLOCKING_SHUTIL,
    _ASYNC_BLOCKING_SUBPROCESS,
    _AUTH_PARAM_HINTS,
    _DB_QUERY_METHODS,
    _DB_RECEIVER_HINTS,
    _HTTP_CLIENTS,
    _HTTP_TIMEOUT_CALLS,
    _PUBLIC_ROUTE_HINTS,
    _SECRET_PLACEHOLDER_HINTS,
    _SECRET_VAR_RE,
    _SUBPROCESS_CALLS,
    _UNCLOSED_RESOURCE_RECVS,
    _call_name_parts,
    _is_dynamic_sql_arg,
    _shannon_entropy,
)
from knowledge_portal.generators.audit.reliability_scan import (
    ProductionScanner,
    ScanSinks,
    _Ctx,
)

logger = get_logger(__name__)

__all__ = [
    "_ASYNC_BLOCKING_OS",
    "_ASYNC_BLOCKING_PATH_METHODS",
    "_ASYNC_BLOCKING_SHUTIL",
    "_ASYNC_BLOCKING_SUBPROCESS",
    "_AUTH_PARAM_HINTS",
    "_DB_QUERY_METHODS",
    "_DB_RECEIVER_HINTS",
    "_HTTP_CLIENTS",
    "_HTTP_TIMEOUT_CALLS",
    "_PUBLIC_ROUTE_HINTS",
    "_SECRET_PLACEHOLDER_HINTS",
    "_SECRET_VAR_RE",
    "_SUBPROCESS_CALLS",
    "_UNCLOSED_RESOURCE_RECVS",
    "_call_name_parts",
    "_is_dynamic_sql_arg",
    "_scan_python_ast_v4",
    "_shannon_entropy",
]


def _scan_python_ast_v4(
    rel: str,
    src: str,
    is_test: bool,
    is_cli: bool,
    owasp_findings: list[dict[str, Any]],
    silent_except: list[dict[str, Any]],
    missing_timeout: list[dict[str, Any]],
    async_blocking: list[dict[str, Any]],
    obs_samples: list[dict[str, Any]],
    n_plus_one: list[dict[str, Any]],
    unprotected_routes: list[dict[str, Any]],
    missing_resp_model: list[dict[str, Any]],
    test_smells: list[dict[str, Any]],
    counters: Counter[str],
    py_runtime_v2: list[dict[str, Any]] | None = None,
) -> None:
    """Single-pass Python AST scanner for all ADR-075 + ADR-080 P0.1/P0.2 checks."""
    try:
        tree = astcache.parse(src)
    except (SyntaxError, ValueError, RecursionError) as exc:
        logger.debug("skip unparsable %s: %s", rel, exc)
        return

    if is_test:
        scan_test_smells(tree, rel, test_smells)
        return

    sinks = ScanSinks(
        owasp_findings=owasp_findings,
        silent_except=silent_except,
        missing_timeout=missing_timeout,
        async_blocking=async_blocking,
        obs_samples=obs_samples,
        n_plus_one=n_plus_one,
        unprotected_routes=unprotected_routes,
        missing_resp_model=missing_resp_model,
        test_smells=test_smells,
        counters=counters,
        py_runtime_v2=py_runtime_v2 if py_runtime_v2 is not None else [],
    )
    declared_routers, protected_routers = collect_routers(tree)
    scanner = ProductionScanner(rel, src.splitlines(), is_cli, sinks, declared_routers, protected_routers)
    scanner.visit(tree, _Ctx())
