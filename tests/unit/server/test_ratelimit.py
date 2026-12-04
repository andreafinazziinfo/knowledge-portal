"""Token-bucket limiter unit tests driven by a fake clock."""

from __future__ import annotations

import threading

import pytest

from knowledge_portal.core.ratelimit import TokenBucketLimiter, limiter_from_env, parse_rate, retry_after_header


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_parse_rate_variants():
    assert parse_rate("30/min") == (30, 60.0)
    assert parse_rate("5/s") == (5, 1.0)
    assert parse_rate("100/hour") == (100, 3600.0)
    assert parse_rate("10") == (10, 60.0)
    assert parse_rate("0") is None
    assert parse_rate("0/min") is None
    assert parse_rate(None) == (30, 60.0)
    assert parse_rate("") == (30, 60.0)
    assert parse_rate("garbage") == (30, 60.0)
    assert parse_rate("5/fortnight") == (30, 60.0)


def test_limiter_from_env_disabled_and_enabled():
    assert limiter_from_env("0") is None
    assert isinstance(limiter_from_env("3/min"), TokenBucketLimiter)


def test_burst_then_block_then_refill():
    clock = FakeClock()
    lim = TokenBucketLimiter(3, 60.0, clock=clock)
    assert [lim.acquire("a")[0] for _ in range(3)] == [True, True, True]
    ok, retry = lim.acquire("a")
    assert ok is False and retry == pytest.approx(20.0)
    clock.now += 19.9
    assert lim.acquire("a")[0] is False
    clock.now += 0.2
    assert lim.acquire("a")[0] is True
    assert lim.acquire("a")[0] is False


def test_keys_are_independent_and_capacity_is_capped():
    clock = FakeClock()
    lim = TokenBucketLimiter(2, 10.0, clock=clock)
    assert lim.acquire("a")[0] and lim.acquire("a")[0] and not lim.acquire("a")[0]
    assert lim.acquire("b")[0]
    clock.now += 10_000  # long idle must not bank more than `capacity` tokens
    assert [lim.acquire("a")[0] for _ in range(3)] == [True, True, False]


def test_retry_after_header_is_whole_seconds_at_least_one():
    assert retry_after_header(0.2) == "1"
    assert retry_after_header(20.0) == "20"
    assert retry_after_header(20.1) == "21"


def test_eviction_bounds_memory():
    clock = FakeClock()
    lim = TokenBucketLimiter(1, 1.0, clock=clock, max_keys=50)
    for i in range(200):
        lim.acquire(f"k{i}")
        clock.now += 0.001
    assert len(lim) <= 51
    clock.now += 5
    for i in range(60):
        lim.acquire(f"n{i}")
    assert len(lim) <= 51


def test_thread_safety_never_over_grants():
    lim = TokenBucketLimiter(50, 3600.0)  # refill is negligible during the test
    granted: list[bool] = []

    def worker() -> None:
        for _ in range(20):
            granted.append(lim.acquire("shared")[0])

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(granted) == 200
    assert 50 <= sum(granted) <= 51  # at most one token of refill may accrue


def test_invalid_construction():
    with pytest.raises(ValueError):
        TokenBucketLimiter(0, 60.0)
    with pytest.raises(ValueError):
        TokenBucketLimiter(1, 0)
