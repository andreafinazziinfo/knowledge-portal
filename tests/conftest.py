"""Suite-wide test defaults."""

import pytest


@pytest.fixture(autouse=True)
def _no_rate_limit_by_default(monkeypatch):
    """Disable the per-IP rate limiter unless a test opts in.

    The limiter's buckets live at module level and every test client is 127.0.0.1, so with pytest-xdist
    many unrelated HTTP tests in one worker would share a bucket and start getting 429s. Tests that check
    rate limiting set PORTAL_RATE_LIMIT themselves (monkeypatch overrides this default) and reset buckets.
    """
    monkeypatch.setenv("PORTAL_RATE_LIMIT", "0")
