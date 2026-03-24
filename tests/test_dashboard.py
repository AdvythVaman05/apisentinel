from __future__ import annotations

import json

from apisentinel.dashboard import create_app, display_url_for_dashboard
from apisentinel.monitor import CheckResult, SnapshotStore


def test_healthz():
    store = SnapshotStore()
    app = create_app(store)
    rv = app.test_client().get("/healthz")
    assert rv.status_code == 200
    assert json.loads(rv.data)["status"] == "ok"


def test_index_shows_rows():
    store = SnapshotStore()
    store.update(
        CheckResult(
            name="A",
            url="https://api.example.com/v1?token=leaked_token_value_99",
            ok=True,
            status_code=200,
            latency_ms=12.3,
            failures=0,
            last_error=None,
            json_valid=True,
        )
    )
    app = create_app(store)
    rv = app.test_client().get("/")
    assert rv.status_code == 200
    body = rv.data.decode("utf-8")
    assert "A" in body
    assert "leaked_token_value_99" not in body
    assert "https://api.example.com/v1" in body


def test_rate_limit_returns_429():
    store = SnapshotStore()
    app = create_app(store, rate_per_minute=2)
    c = app.test_client()
    assert c.get("/healthz").status_code == 200
    assert c.get("/healthz").status_code == 200
    assert c.get("/healthz").status_code == 429


def test_display_url_strips_query():
    assert "secret" not in display_url_for_dashboard("https://h/path?q=secret")
