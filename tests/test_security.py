from __future__ import annotations

import pytest
from apisentinel.security import RateLimiter, SecurityError, validate_url


def test_validate_url_rejects_non_http():
    with pytest.raises(SecurityError):
        validate_url("ftp://example.com")


def test_rate_limiter_blocks_excess():
    lim = RateLimiter(limit=2, window_seconds=60.0)
    lim.check("https://example.com/a")
    lim.check("https://example.com/a")
    with pytest.raises(SecurityError, match="rate limit"):
        lim.check("https://example.com/a")
