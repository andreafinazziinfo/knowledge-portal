"""Knowledge Portal standalone threading HTTP & SSE server (facade).

The implementation lives in :mod:`knowledge_portal.http`; this module keeps every historical name importable
(``from knowledge_portal.server import run_server, PortalRequestHandler, safe_resolve_under, ...``) and exposes
:func:`iter_routes` for tooling that documents the API.

Assigning to a re-exported name (``monkeypatch.setattr(server, "_ENGINE_TTL_SEC", 0)``) is propagated to the
module that owns it, so the behaviour of the former single-module server is preserved for embedders and tests.
"""

from __future__ import annotations

import sys
import types
from collections.abc import Callable, Iterator
from typing import Any

from knowledge_portal.core.gitsafe import safe_git_ref  # noqa: F401
from knowledge_portal.core.paths import portal_dir_for, resolve_paths, resolve_ui_dir  # noqa: F401
from knowledge_portal.core.ratelimit import TokenBucketLimiter, limiter_from_env, retry_after_header  # noqa: F401
from knowledge_portal.http import (
    engine_cache,
    graph_stats,
    handler,
    lifecycle,
    params,
    ratelimit,
    rebuild,
    routes_api,
    routes_engine,
    routes_post,
    routes_probe,
    security,
    sse,
    static,
    telemetry,
)
from knowledge_portal.http.engine_cache import (  # noqa: F401
    _ENGINE_CACHE,
    _ENGINE_LOCK,
    _ENGINE_TTL_SEC,
    _data_fingerprint,
    _engine,
    get_engine,
    invalidate_engine_cache,
)
from knowledge_portal.http.graph_stats import _compute_graph_stats  # noqa: F401
from knowledge_portal.http.handler import MAX_POST_BYTES, PortalRequestHandler, get_template_dir  # noqa: F401
from knowledge_portal.http.lifecycle import (  # noqa: F401
    _graceful_stop,
    _install_signal_handlers,
    _PortalServer,
    _shutdown_timeout,
    run_server,
)
from knowledge_portal.http.params import _TRUE, BadRequest, _b, _clamp_int, _csv, _i, _P, _qint, _s  # noqa: F401
from knowledge_portal.http.ratelimit import (  # noqa: F401
    _LIMITER_LOCK,
    _LIMITER_STATE,
    _RATE_LIMITED_PATHS,
    DEFAULT_RATE_LIMIT,
    _get_limiter,
)
from knowledge_portal.http.routes_api import (  # noqa: F401
    _GET_ROUTES,
    _api_arch_diff,
    _api_audit_report,
    _api_backlinks,
    _api_data_contracts,
    _api_endpoints,
    _api_file,
    _api_mission_pack,
    _api_pr_context,
    _api_runtime_modes,
    _api_search,
    _api_stats,
    _api_test_oracle,
    _api_tree,
)
from knowledge_portal.http.routes_engine import _DETAIL, _ENGINE_GET, _make_engine_route  # noqa: F401
from knowledge_portal.http.routes_post import _POST_ROUTES, _post_codemode, _post_rebuild, _post_task_tool  # noqa: F401
from knowledge_portal.http.routes_probe import (  # noqa: F401
    _PROBE_ROUTES,
    _READY_CACHE,
    _probe_healthz,
    _probe_readyz,
    _readiness_reasons,
)
from knowledge_portal.http.security import (  # noqa: F401
    _DENY_BASENAMES,
    _DENY_PARTS,
    _DENY_SUFFIXES,
    _LOOPBACK_HOSTS,
    _STATIC_UI_SUFFIXES,
    _TEXT_BASENAMES,
    _TEXT_EXTENSIONS,
    _WILDCARD_HOSTS,
    MAX_FILE_BYTES,
    PORTAL_CSP,
    _is_loopback_host,
    _is_public_read,
    _part_violations,
    _require_auth_mode,
    _split_env_list,
    _split_host,
    is_text_file_allowed,
    resolve_startup_token,
    safe_resolve_text_file,
    safe_resolve_under,
)
from knowledge_portal.http.sse import _SHUTDOWN, _SSE_SLOTS, MAX_SSE_CLIENTS, _api_live_events  # noqa: F401
from knowledge_portal.http.telemetry import (  # noqa: F401
    _PREV_CPU_SAMPLE,
    _SERVER_START_TIME,
    _api_live_status,
    _api_meta_head,
    _api_rebuild_status,
    _api_telemetry,
    _live_status,
    _sample_cpu_pct,
)

_IMPLEMENTATION_MODULES = (
    engine_cache,
    graph_stats,
    handler,
    lifecycle,
    params,
    ratelimit,
    rebuild,
    routes_api,
    routes_engine,
    routes_post,
    routes_probe,
    security,
    sse,
    static,
    telemetry,
)


def iter_routes() -> Iterator[tuple[str, str, Callable[..., Any]]]:
    """Yield ``(method, path, handler)`` for every registered route, sorted by path within each method.

    Includes the unauthenticated health probes (GET ``/healthz``, ``/readyz``), all ``/api`` GET routes and all
    POST routes. Handlers take ``(request_handler, query)`` for GET API routes and ``(request_handler)`` for
    probes and POST routes.
    """
    for path, probe_fn in sorted(_PROBE_ROUTES.items()):
        yield "GET", path, probe_fn
    for path, get_fn in sorted(_GET_ROUTES.items()):
        yield "GET", path, get_fn
    for path, post_fn in sorted(_POST_ROUTES.items()):
        yield "POST", path, post_fn


class _FacadeModule(types.ModuleType):
    """Module type that forwards attribute assignment to the implementation modules owning the name."""

    def __setattr__(self, name: str, value: Any) -> None:
        """Set ``name`` here and on every implementation module that defines it."""
        super().__setattr__(name, value)
        for mod in _IMPLEMENTATION_MODULES:
            if name in vars(mod):
                setattr(mod, name, value)


sys.modules[__name__].__class__ = _FacadeModule
