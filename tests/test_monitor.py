from __future__ import annotations

import logging
from unittest.mock import MagicMock, patch

import pytest
import requests
from apisentinel.config import EndpointSpec, GlobalDefaults
from apisentinel.monitor import (
    SnapshotStore,
    _validate_json_body,
    check_once,
)
from apisentinel.security import RateLimiter


@pytest.fixture
def null_logger():
    log = logging.getLogger("test-apisentinel")
    log.handlers.clear()
    log.addHandler(logging.NullHandler())
    log.setLevel(logging.DEBUG)
    return log


def test_validate_json_body_ok():
    ok, err = _validate_json_body('{"a": 1}', None)
    assert ok and err is None


def test_validate_json_body_schema_fails():
    schema = {"type": "object", "required": ["b"]}
    ok, err = _validate_json_body('{"a": 1}', schema)
    assert not ok and err == "response failed JSON schema validation"


def test_check_once_success(null_logger):
    ep = EndpointSpec(name="t", url="https://example.com/x")
    defaults = GlobalDefaults(retries=0)
    session = MagicMock()
    resp = MagicMock()
    resp.status_code = 200
    resp.content = b"{}"
    resp.encoding = "utf-8"
    resp.headers = {}
    session.request.return_value = resp
    lim = RateLimiter(limit=100, window_seconds=60.0)

    r = check_once(ep, defaults, session, lim, null_logger)
    assert r.ok
    assert r.status_code == 200
    assert r.json_valid is None


def test_check_once_retries_then_succeeds(null_logger):
    ep = EndpointSpec(name="t", url="https://example.com/x")
    defaults = GlobalDefaults(
        retries=2,
        backoff_base_seconds=0.01,
        max_backoff_seconds=0.02,
    )
    session = MagicMock()
    bad = MagicMock(status_code=500, content=b"{}", encoding="utf-8", headers={})
    good = MagicMock(status_code=200, content=b"{}", encoding="utf-8", headers={})
    session.request.side_effect = [bad, good]
    lim = RateLimiter(limit=100, window_seconds=60.0)

    with patch("apisentinel.monitor.time.sleep"):
        r = check_once(ep, defaults, session, lim, null_logger)

    assert r.ok
    assert session.request.call_count == 2


def test_check_once_timeout(null_logger):
    ep = EndpointSpec(name="t", url="https://example.com/x")
    defaults = GlobalDefaults(retries=0, timeout_seconds=1.0)
    session = MagicMock()
    session.request.side_effect = requests.Timeout()
    lim = RateLimiter(limit=100, window_seconds=60.0)

    with patch("apisentinel.monitor.time.sleep"):
        r = check_once(ep, defaults, session, lim, null_logger)

    assert not r.ok
    assert r.last_error == "request timed out"


def test_snapshot_store_failed_runs_accumulate():
    store = SnapshotStore()
    ep = "e1"
    from apisentinel.monitor import CheckResult

    store.update(
        CheckResult(
            name=ep,
            url="https://x",
            ok=False,
            status_code=None,
            latency_ms=None,
            failures=1,
            last_error="x",
            json_valid=None,
        )
    )
    store.update(
        CheckResult(
            name=ep,
            url="https://x",
            ok=True,
            status_code=200,
            latency_ms=1.0,
            failures=0,
            last_error=None,
            json_valid=None,
        )
    )
    rows = store.all()
    assert len(rows) == 1
    assert rows[0].failed_runs == 1
