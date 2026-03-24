"""
Minimal Flask dashboard for monitor snapshot data.
"""

from __future__ import annotations

import time
from collections import deque
from threading import Lock
from typing import Any
from urllib.parse import urlparse

from flask import Flask, Response, abort, render_template_string

from apisentinel.monitor import SnapshotStore

_DASH_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>API Sentinel</title>
  <style>
    :root {
      --bg: #f4f4f4;
      --fg: #222;
      --muted: #555;
      --border: #ccc;
      --ok: #0d6b0d;
      --bad: #a30000;
      --card: #fff;
    }
    * { box-sizing: border-box; }
    body {
      font-family: Georgia, "Times New Roman", serif;
      background: var(--bg);
      color: var(--fg);
      margin: 0;
      padding: 1.5rem;
      line-height: 1.45;
    }
    h1 { font-size: 1.35rem; font-weight: 600; margin: 0 0 0.25rem 0; }
    .sub { color: var(--muted); font-size: 0.9rem; margin-bottom: 1.25rem; }
    table {
      width: 100%;
      border-collapse: collapse;
      background: var(--card);
      border: 1px solid var(--border);
    }
    th, td {
      text-align: left;
      padding: 0.5rem 0.65rem;
      border-bottom: 1px solid var(--border);
      font-size: 0.95rem;
    }
    th { background: #eaeaea; font-weight: 600; }
    tr:last-child td { border-bottom: none; }
    .status-ok { color: var(--ok); font-weight: 600; }
    .status-bad { color: var(--bad); font-weight: 600; }
    .num { font-variant-numeric: tabular-nums; }
    footer {
      margin-top: 1rem;
      color: var(--muted);
      font-size: 0.85rem;
    }
  </style>
</head>
<body>
  <h1>API Sentinel</h1>
  <p class="sub">Status refreshes on each page load. No authentication secrets are shown.</p>
  <table>
    <thead>
      <tr>
        <th>Endpoint</th>
        <th>Target</th>
        <th>Status</th>
        <th>HTTP</th>
        <th>Latency (ms)</th>
        <th>Retry failures (last check)</th>
        <th>Failed runs (cumulative)</th>
        <th>JSON</th>
      </tr>
    </thead>
    <tbody>
      {% for row in rows %}
      <tr>
        <td>{{ row.name }}</td>
        <td>{{ row.display_url }}</td>
        <td class="{{ 'status-ok' if row.ok else 'status-bad' }}">{{ 'OK' if row.ok else 'FAIL' }}</td>
        <td class="num">{{ row.status }}</td>
        <td class="num">{{ row.latency }}</td>
        <td class="num">{{ row.failures }}</td>
        <td class="num">{{ row.failed_runs }}</td>
        <td>{{ row.json_state }}</td>
      </tr>
      {% endfor %}
    </tbody>
  </table>
  <footer>Last build: {{ build_ts }} UTC · Snapshot only; query strings omitted from targets.</footer>
</body>
</html>
"""


def display_url_for_dashboard(url: str) -> str:
    """Hide query strings and fragments; reduce accidental secret leakage."""
    try:
        p = urlparse(url)
        path = p.path or "/"
        host = p.netloc or ""
        return f"{p.scheme}://{host}{path}"
    except Exception:
        return "(invalid url)"


class _SlidingIpLimiter:
    def __init__(self, max_per_minute: int) -> None:
        self._max = max(1, max_per_minute)
        self._lock = Lock()
        self._hits: dict[str, deque[float]] = {}

    def allow(self, ip: str) -> bool:
        now = time.monotonic()
        window = 60.0
        with self._lock:
            dq = self._hits.setdefault(ip, deque())
            while dq and now - dq[0] > window:
                dq.popleft()
            if len(dq) >= self._max:
                return False
            dq.append(now)
            return True


def create_app(store: SnapshotStore, *, rate_per_minute: int = 120) -> Flask:
    app = Flask(__name__)
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    limiter = _SlidingIpLimiter(rate_per_minute)

    @app.before_request
    def _limit() -> None:
        from flask import request

        ip = request.remote_addr or "unknown"
        if not limiter.allow(ip):
            abort(429)

    @app.route("/")
    def index() -> str:
        rows: list[dict[str, Any]] = []
        for r in store.all():
            rows.append(
                {
                    "name": r.name,
                    "display_url": display_url_for_dashboard(r.url),
                    "ok": r.ok,
                    "status": "—" if r.status_code is None else str(r.status_code),
                    "latency": "—" if r.latency_ms is None else f"{r.latency_ms:.1f}",
                    "failures": str(r.failures),
                    "failed_runs": str(r.failed_runs),
                    "json_state": "—"
                    if r.json_valid is None
                    else ("ok" if r.json_valid else "invalid"),
                }
            )
        from datetime import datetime, timezone

        build_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        return render_template_string(_DASH_PAGE, rows=rows, build_ts=build_ts)

    @app.route("/healthz")
    def healthz() -> Response:
        from flask import jsonify

        return jsonify({"status": "ok"})

    return app
