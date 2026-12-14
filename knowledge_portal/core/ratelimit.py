"""Small thread-safe token-bucket rate limiter keyed by client identifier (stdlib only)."""

from __future__ import annotations

import math
import re
import threading
import time
from collections.abc import Callable

DEFAULT_RATE = "30/min"
_UNITS = {"s": 1.0, "sec": 1.0, "second": 1.0, "m": 60.0, "min": 60.0, "minute": 60.0, "h": 3600.0, "hour": 3600.0}
_SPEC_RE = re.compile(r"^\s*(\d+)\s*(?:/\s*(\d*)\s*([a-z]+))?\s*$", re.IGNORECASE)


def parse_rate(spec: str | None, default: str = DEFAULT_RATE) -> tuple[int, float] | None:
    """Parse "30/min", "5/s", "100/hour" or "10" (per minute) into (count, period_seconds).

    Returns None when limiting is disabled ("0"). Invalid specs fall back to ``default``.
    """
    raw = default if spec is None or not spec.strip() else spec
    for candidate in (raw, default):
        m = _SPEC_RE.match(candidate)
        if not m:
            continue
        count = int(m.group(1))
        if count == 0:
            return None
        unit = (m.group(3) or "min").lower()
        mult = int(m.group(2)) if m.group(2) else 1
        if unit not in _UNITS or mult < 1:
            continue
        return count, _UNITS[unit] * mult
    return None


class TokenBucketLimiter:
    """Per-key token buckets: ``capacity`` tokens refilled evenly over ``period`` seconds."""

    def __init__(
        self,
        capacity: int,
        period: float,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 10_000,
    ) -> None:
        if capacity < 1 or period <= 0:
            raise ValueError("capacity must be >= 1 and period > 0")
        self.capacity = capacity
        self.period = period
        self._rate = capacity / period  # tokens per second
        self._clock = clock
        self._max_keys = max_keys
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[float, float]] = {}  # key -> (tokens, last_ts)

    def acquire(self, key: str, cost: float = 1.0) -> tuple[bool, float]:
        """Try to take ``cost`` tokens. Returns (allowed, retry_after_seconds)."""
        now = self._clock()
        with self._lock:
            tokens, last = self._buckets.get(key, (float(self.capacity), now))
            tokens = min(float(self.capacity), tokens + max(0.0, now - last) * self._rate)
            if tokens >= cost:
                self._buckets[key] = (tokens - cost, now)
                allowed, retry = True, 0.0
            else:
                self._buckets[key] = (tokens, now)
                allowed, retry = False, (cost - tokens) / self._rate
            if len(self._buckets) > self._max_keys:
                self._evict(now)
        return allowed, retry

    def _evict(self, now: float) -> None:
        """Drop buckets that have fully refilled (equivalent to absent); then oldest if still too big."""
        full_after = self.period
        for k in [k for k, (_, ts) in self._buckets.items() if now - ts >= full_after]:
            del self._buckets[k]
        if len(self._buckets) > self._max_keys:
            for k in sorted(self._buckets, key=lambda k: self._buckets[k][1])[: len(self._buckets) - self._max_keys]:
                del self._buckets[k]

    def __len__(self) -> int:
        with self._lock:
            return len(self._buckets)


def retry_after_header(seconds: float) -> str:
    return str(max(1, math.ceil(seconds)))


def limiter_from_env(spec: str | None, clock: Callable[[], float] = time.monotonic) -> TokenBucketLimiter | None:
    """Build a limiter from a PORTAL_RATE_LIMIT-style spec; None when disabled."""
    parsed = parse_rate(spec)
    if parsed is None:
        return None
    return TokenBucketLimiter(parsed[0], parsed[1], clock=clock)
