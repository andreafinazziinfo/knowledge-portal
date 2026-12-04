"""Rate-limit wiring: which paths are limited and the process-wide limiter built from PORTAL_RATE_LIMIT."""

from __future__ import annotations

import os
import threading

from knowledge_portal.core.ratelimit import TokenBucketLimiter, limiter_from_env

_RATE_LIMITED_PATHS = frozenset(
    {
        "/api/rebuild",
        "/api/sync",
        "/api/codemode",
        "/api/slice-for-task",
        "/api/check-diff",
        "/api/handoff-pack",
        "/api/impact",
        "/api/context-pack",
        "/api/search",
        "/api/mission-pack",
    }
)
DEFAULT_RATE_LIMIT = "30/min"
_LIMITER_LOCK = threading.Lock()
_LIMITER_STATE: tuple[str, TokenBucketLimiter | None] | None = None


def _get_limiter() -> TokenBucketLimiter | None:
    """Return the limiter for the current PORTAL_RATE_LIMIT spec (rebuilt when the spec changes)."""
    global _LIMITER_STATE  # noqa: PLW0603
    spec = os.environ.get("PORTAL_RATE_LIMIT", DEFAULT_RATE_LIMIT)
    with _LIMITER_LOCK:
        if _LIMITER_STATE is None or _LIMITER_STATE[0] != spec:
            _LIMITER_STATE = (spec, limiter_from_env(spec))
        return _LIMITER_STATE[1]
