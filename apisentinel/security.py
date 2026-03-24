"""
Security helpers: URL validation, input bounds, safe error surfaces, rate limiting.
"""

from __future__ import annotations

import collections
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

ALLOWED_SCHEMES = frozenset({"http", "https"})
MAX_URL_LENGTH = 2048
MAX_HEADER_COUNT = 32
MAX_HEADER_KEY_LENGTH = 256
MAX_HEADER_VALUE_LENGTH = 8192
MAX_BODY_BYTES = 512 * 1024
MAX_ENDPOINT_NAME_LENGTH = 128
MAX_CONFIG_ENDPOINTS = 100


class SecurityError(ValueError):
    """Raised when validation fails; message is safe for operator display."""


def safe_error_message(exc: BaseException, *, public_hint: str | None = None) -> str:
    """Return a non-sensitive description for logs/UI."""
    if public_hint:
        return public_hint
    return type(exc).__name__


def validate_endpoint_name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > MAX_ENDPOINT_NAME_LENGTH:
        raise SecurityError("endpoint name must be 1–128 characters")
    if not re.match(r"^[\w\- .]+$", name):
        raise SecurityError("endpoint name contains invalid characters")
    return name


def validate_url(url: str) -> str:
    if not isinstance(url, str):
        raise SecurityError("url must be a string")
    u = url.strip()
    if len(u) > MAX_URL_LENGTH:
        raise SecurityError("url exceeds maximum length")
    parsed = urlparse(u)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise SecurityError("url must use http or https")
    if not parsed.netloc:
        raise SecurityError("url is missing host")
    if parsed.username is not None or parsed.password is not None:
        raise SecurityError("url must not embed credentials; use headers if needed")
    host = parsed.hostname
    if not host:
        raise SecurityError("url host is invalid")
    return u


def validate_headers(headers: Any) -> dict[str, str]:
    if headers is None:
        return {}
    if not isinstance(headers, dict):
        raise SecurityError("headers must be an object mapping strings to strings")
    if len(headers) > MAX_HEADER_COUNT:
        raise SecurityError("too many headers")
    out: dict[str, str] = {}
    for k, v in headers.items():
        if not isinstance(k, str) or not isinstance(v, str):
            raise SecurityError("header names and values must be strings")
        key = k.strip()
        if not key or len(key) > MAX_HEADER_KEY_LENGTH:
            raise SecurityError("invalid header name")
        if len(v) > MAX_HEADER_VALUE_LENGTH:
            raise SecurityError("header value too long")
        lk = key.lower()
        if lk in {"authorization", "cookie", "set-cookie", "proxy-authorization"}:
            raise SecurityError("sensitive headers are not allowed in config")
        out[key] = v
    return out


def validate_json_body(body: Any) -> str | None:
    if body is None:
        return None
    if not isinstance(body, str):
        raise SecurityError("body must be a string or null")
    raw = body.encode("utf-8")
    if len(raw) > MAX_BODY_BYTES:
        raise SecurityError("body exceeds maximum size")
    return body


@dataclass
class RateLimiter:
    """Simple per-key sliding window: max `limit` calls per `window_seconds`."""

    limit: int
    window_seconds: float
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _hits: dict[str, collections.deque[float]] = field(
        default_factory=dict, repr=False
    )

    def check(self, key: str) -> None:
        """Raise SecurityError if rate limit exceeded."""
        now = time.monotonic()
        window = self.window_seconds
        with self._lock:
            dq = self._hits.setdefault(key, collections.deque())
            while dq and now - dq[0] > window:
                dq.popleft()
            if len(dq) >= self.limit:
                raise SecurityError("rate limit exceeded for this target")
            dq.append(now)
