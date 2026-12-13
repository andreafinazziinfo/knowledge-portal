"""Knowledge Portal standalone threading HTTP & SSE server (deprecated facade).

The implementation lives in :mod:`knowledge_portal.http`. Stable public API of this module (never deprecated):
:func:`run_server` and :func:`iter_routes`. Every other historical name (``PortalRequestHandler``,
``safe_resolve_under``, ``_ENGINE_TTL_SEC``, ...) is still importable but emits a ``DeprecationWarning``
(removal in 2.0): import it from the ``knowledge_portal.http.*`` module that owns it.

Assigning to such a name (``monkeypatch.setattr(server, "_ENGINE_TTL_SEC", 0)``) is still propagated to the module
that owns it, so embedders that patch through the historical path keep working until the removal.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

from knowledge_portal.core.facade import install_deprecated_facade
from knowledge_portal.http import routes_api, routes_post, routes_probe
from knowledge_portal.http.lifecycle import run_server as run_server

_FORWARD: dict[str, tuple[str, ...]] = {
    "knowledge_portal.core.gitsafe": ("safe_git_ref",),
    "knowledge_portal.core.paths": ("portal_dir_for", "resolve_paths", "resolve_ui_dir"),
    "knowledge_portal.core.ratelimit": ("TokenBucketLimiter", "limiter_from_env", "retry_after_header"),
    "knowledge_portal.http": (
        "engine_cache",
        "graph_stats",
        "handler",
        "lifecycle",
        "params",
        "ratelimit",
        "rebuild",
        "routes_api",
        "routes_engine",
        "routes_post",
        "routes_probe",
        "security",
        "sse",
        "static",
        "telemetry",
    ),
    "knowledge_portal.http.engine_cache": (
        "_ENGINE_CACHE",
        "_ENGINE_LOCK",
        "_ENGINE_TTL_SEC",
        "_data_fingerprint",
        "_engine",
        "get_engine",
        "invalidate_engine_cache",
    ),
    "knowledge_portal.http.graph_stats": ("_compute_graph_stats",),
    "knowledge_portal.http.handler": ("MAX_POST_BYTES", "PortalRequestHandler", "get_template_dir"),
    "knowledge_portal.http.lifecycle": (
        "_PortalServer",
        "_graceful_stop",
        "_install_signal_handlers",
        "_shutdown_timeout",
    ),
    "knowledge_portal.http.params": ("BadRequest", "_P", "_TRUE", "_b", "_clamp_int", "_csv", "_i", "_qint", "_s"),
    "knowledge_portal.http.ratelimit": (
        "DEFAULT_RATE_LIMIT",
        "_LIMITER_LOCK",
        "_LIMITER_STATE",
        "_RATE_LIMITED_PATHS",
        "_get_limiter",
    ),
    "knowledge_portal.http.routes_api": (
        "_GET_ROUTES",
        "_api_arch_diff",
        "_api_audit_report",
        "_api_backlinks",
        "_api_data_contracts",
        "_api_endpoints",
        "_api_file",
        "_api_mission_pack",
        "_api_pr_context",
        "_api_runtime_modes",
        "_api_search",
        "_api_stats",
        "_api_test_oracle",
        "_api_tree",
    ),
    "knowledge_portal.http.routes_engine": ("_DETAIL", "_ENGINE_GET", "_make_engine_route"),
    "knowledge_portal.http.routes_post": ("_POST_ROUTES", "_post_codemode", "_post_rebuild", "_post_task_tool"),
    "knowledge_portal.http.routes_probe": (
        "_PROBE_ROUTES",
        "_READY_CACHE",
        "_probe_healthz",
        "_probe_readyz",
        "_readiness_reasons",
    ),
    "knowledge_portal.http.security": (
        "MAX_FILE_BYTES",
        "PORTAL_CSP",
        "_DENY_BASENAMES",
        "_DENY_PARTS",
        "_DENY_SUFFIXES",
        "_LOOPBACK_HOSTS",
        "_STATIC_UI_SUFFIXES",
        "_TEXT_BASENAMES",
        "_TEXT_EXTENSIONS",
        "_WILDCARD_HOSTS",
        "_is_loopback_host",
        "_is_public_read",
        "_part_violations",
        "_require_auth_mode",
        "_split_env_list",
        "_split_host",
        "is_text_file_allowed",
        "resolve_startup_token",
        "safe_resolve_text_file",
        "safe_resolve_under",
    ),
    "knowledge_portal.http.sse": ("MAX_SSE_CLIENTS", "_SHUTDOWN", "_SSE_SLOTS", "_api_live_events"),
    "knowledge_portal.http.telemetry": (
        "_PREV_CPU_SAMPLE",
        "_SERVER_START_TIME",
        "_api_live_status",
        "_api_meta_head",
        "_api_rebuild_status",
        "_api_telemetry",
        "_live_status",
        "_sample_cpu_pct",
    ),
}

_ALIASES: dict[str, str] = {
    "Any": "typing:Any",
    "Callable": "collections.abc:Callable",
    "Iterator": "collections.abc:Iterator",
}


def iter_routes() -> Iterator[tuple[str, str, Callable[..., Any]]]:
    """Yield ``(method, path, handler)`` for every registered route, sorted by path within each method.

    Includes the unauthenticated health probes (GET ``/healthz``, ``/readyz``), all ``/api`` GET routes and all
    POST routes. Handlers take ``(request_handler, query)`` for GET API routes and ``(request_handler)`` for
    probes and POST routes.
    """
    for path, probe_fn in sorted(routes_probe._PROBE_ROUTES.items()):
        yield "GET", path, probe_fn
    for path, get_fn in sorted(routes_api._GET_ROUTES.items()):
        yield "GET", path, get_fn
    for path, post_fn in sorted(routes_post._POST_ROUTES.items()):
        yield "POST", path, post_fn


install_deprecated_facade(__name__, _FORWARD, _ALIASES, public=("iter_routes", "run_server"))
