"""
HTTP monitoring: status, latency, timeouts, retries, JSON validation.
"""

from __future__ import annotations

import json
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import jsonschema
import requests
from requests import Response

from apisentinel.config import AppConfig, EndpointSpec, GlobalDefaults
from apisentinel.logger import log_structured
from apisentinel.security import RateLimiter, SecurityError, safe_error_message


@dataclass
class CheckResult:
    name: str
    url: str
    ok: bool
    status_code: int | None
    latency_ms: float | None
    failures: int
    last_error: str | None
    json_valid: bool | None
    checked_at_epoch: float = field(default_factory=time.time)
    failed_runs: int = 0


class SnapshotStore:
    """Thread-safe latest results for the dashboard."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._results: dict[str, CheckResult] = {}

    def update(self, r: CheckResult) -> None:
        with self._lock:
            prev = self._results.get(r.name)
            cumulative = (prev.failed_runs if prev else 0) + (0 if r.ok else 1)
            r.failed_runs = cumulative
            self._results[r.name] = r

    def all(self) -> list[CheckResult]:
        with self._lock:
            return sorted(self._results.values(), key=lambda x: x.name.lower())


def _effective(
    ep: EndpointSpec,
    defaults: GlobalDefaults,
) -> tuple[
    float,
    float,
    int,
    float,
    float,
    int,
    tuple[int, ...],
    dict[str, Any] | None,
]:
    timeout = ep.timeout_seconds if ep.timeout_seconds is not None else defaults.timeout_seconds
    interval = (
        ep.interval_seconds if ep.interval_seconds is not None else defaults.interval_seconds
    )
    retries = ep.retries if ep.retries is not None else defaults.retries
    b_base = (
        ep.backoff_base_seconds
        if ep.backoff_base_seconds is not None
        else defaults.backoff_base_seconds
    )
    b_max = (
        ep.max_backoff_seconds
        if ep.max_backoff_seconds is not None
        else defaults.max_backoff_seconds
    )
    rlm = (
        ep.rate_limit_per_minute
        if ep.rate_limit_per_minute is not None
        else defaults.rate_limit_per_minute
    )
    exp = ep.expected_status if ep.expected_status is not None else defaults.expected_status
    schema = ep.json_schema if ep.json_schema is not None else defaults.json_schema
    return timeout, interval, retries, b_base, b_max, rlm, exp, schema


def _validate_json_body(text: str, schema: dict[str, Any] | None) -> tuple[bool, str | None]:
    try:
        parsed = json.loads(text)
    except ValueError:
        return False, "response is not valid JSON"
    if schema:
        try:
            jsonschema.validate(instance=parsed, schema=schema)
        except jsonschema.exceptions.ValidationError:
            return False, "response failed JSON schema validation"
        except jsonschema.exceptions.SchemaError:
            return False, "invalid JSON schema in config"
    return True, None


def _do_request(
    ep: EndpointSpec,
    timeout: float,
    session: requests.Session,
) -> Response:
    kwargs: dict[str, Any] = {
        "method": ep.method,
        "url": ep.url,
        "headers": ep.headers,
        "timeout": timeout,
    }
    if ep.body is not None and ep.method not in {"GET", "HEAD"}:
        kwargs["data"] = ep.body.encode("utf-8")
    return session.request(**kwargs)


def check_once(
    ep: EndpointSpec,
    defaults: GlobalDefaults,
    session: requests.Session,
    limiter: RateLimiter,
    logger: Any,
) -> CheckResult:
    (
        timeout,
        _interval,
        retries,
        b_base,
        b_max,
        rlm,
        expected_status,
        schema,
    ) = _effective(ep, defaults)

    failures = 0
    last_error: str | None = None
    status_code: int | None = None
    latency_ms: float | None = None
    json_valid: bool | None = None
    ok = False

    for attempt in range(retries + 1):
        try:
            try:
                limiter.check(ep.url)
            except SecurityError as e:
                last_error = str(e)
                failures += 1
                break

            start = time.perf_counter()
            resp = _do_request(ep, timeout, session)
            latency_ms = (time.perf_counter() - start) * 1000.0
            status_code = resp.status_code

            if status_code not in expected_status:
                last_error = f"unexpected status {status_code}"
                failures += 1
                if attempt < retries:
                    sleep = min(b_max, b_base * (2**attempt))
                    sleep *= 0.5 + random.random() * 0.5
                    time.sleep(sleep)
                continue

            if schema is not None:
                try:
                    text = resp.content.decode(resp.encoding or "utf-8", errors="replace")
                except Exception as e:
                    last_error = safe_error_message(e, public_hint="failed to read body")
                    failures += 1
                    json_valid = False
                    if attempt < retries:
                        sleep = min(b_max, b_base * (2**attempt))
                        sleep *= 0.5 + random.random() * 0.5
                        time.sleep(sleep)
                    continue
                jv, jerr = _validate_json_body(text, schema)
                json_valid = jv
                if not jv:
                    last_error = jerr
                    failures += 1
                    if attempt < retries:
                        sleep = min(b_max, b_base * (2**attempt))
                        sleep *= 0.5 + random.random() * 0.5
                        time.sleep(sleep)
                    continue
            else:
                json_valid = None

            ok = True
            last_error = None
            log_structured(
                logger,
                20,
                "check_ok",
                endpoint=ep.name,
                status=status_code,
                latency_ms=round(latency_ms, 2),
            )
            break

        except requests.Timeout:
            last_error = "request timed out"
            failures += 1
            latency_ms = None
            status_code = None
            if attempt < retries:
                sleep = min(b_max, b_base * (2**attempt))
                sleep *= 0.5 + random.random() * 0.5
                time.sleep(sleep)
        except requests.RequestException as e:
            last_error = safe_error_message(e, public_hint="request failed")
            failures += 1
            latency_ms = None
            status_code = None
            if attempt < retries:
                sleep = min(b_max, b_base * (2**attempt))
                sleep *= 0.5 + random.random() * 0.5
                time.sleep(sleep)

    if not ok:
        log_structured(
            logger,
            40,
            "check_failed",
            endpoint=ep.name,
            failures=failures,
            error=last_error,
        )

    return CheckResult(
        name=ep.name,
        url=ep.url,
        ok=ok,
        status_code=status_code,
        latency_ms=latency_ms,
        failures=failures,
        last_error=last_error,
        json_valid=json_valid,
    )


def run_worker(
    ep: EndpointSpec,
    cfg: AppConfig,
    store: SnapshotStore,
    stop_event: threading.Event,
    logger: Any,
) -> None:
    defaults = cfg.defaults
    _timeout, interval, _, _, _, rlm, _, _ = _effective(ep, defaults)
    limiter = RateLimiter(limit=max(1, rlm), window_seconds=60.0)
    session = requests.Session()
    session.headers.update({"User-Agent": "apisentinel/0.1"})

    while not stop_event.is_set():
        result = check_once(ep, defaults, session, limiter, logger)
        store.update(result)
        if stop_event.wait(timeout=interval):
            break
    session.close()
