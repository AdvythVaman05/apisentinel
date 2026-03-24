"""
Load and validate JSON monitoring configuration.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jsonschema import exceptions as jsonschema_exc
from jsonschema import validators

from apisentinel.security import (
    MAX_CONFIG_ENDPOINTS,
    SecurityError,
    validate_endpoint_name,
    validate_headers,
    validate_json_body,
    validate_url,
)


@dataclass(frozen=True)
class GlobalDefaults:
    timeout_seconds: float = 10.0
    interval_seconds: float = 60.0
    retries: int = 2
    backoff_base_seconds: float = 1.0
    max_backoff_seconds: float = 60.0
    rate_limit_per_minute: int = 60
    expected_status: tuple[int, ...] = (200,)
    json_schema: dict[str, Any] | None = None


@dataclass(frozen=True)
class EndpointSpec:
    name: str
    url: str
    method: str = "GET"
    headers: dict[str, str] = field(default_factory=dict)
    body: str | None = None
    timeout_seconds: float | None = None
    interval_seconds: float | None = None
    retries: int | None = None
    backoff_base_seconds: float | None = None
    max_backoff_seconds: float | None = None
    rate_limit_per_minute: int | None = None
    expected_status: tuple[int, ...] | None = None
    json_schema: dict[str, Any] | None = None


@dataclass(frozen=True)
class DashboardConfig:
    host: str = "127.0.0.1"
    port: int = 8765


@dataclass(frozen=True)
class LogConfig:
    file: str | None = None
    level: str = "INFO"


@dataclass(frozen=True)
class AppConfig:
    version: int
    defaults: GlobalDefaults
    endpoints: tuple[EndpointSpec, ...]
    dashboard: DashboardConfig
    log: LogConfig


def _positive_float(v: Any, name: str, max_v: float = 86400.0) -> float:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        raise SecurityError(f"{name} must be a number")
    x = float(v)
    if x <= 0 or x > max_v:
        raise SecurityError(f"{name} out of allowed range")
    return x


def _nonneg_int(v: Any, name: str, max_v: int = 1000) -> int:
    if not isinstance(v, int) or isinstance(v, bool):
        raise SecurityError(f"{name} must be an integer")
    if v < 0 or v > max_v:
        raise SecurityError(f"{name} out of allowed range")
    return v


def _optional_float(d: dict[str, Any], key: str) -> float | None:
    if key not in d or d[key] is None:
        return None
    return _positive_float(d[key], key)


def _optional_int(d: dict[str, Any], key: str) -> int | None:
    if key not in d or d[key] is None:
        return None
    return _nonneg_int(d[key], key)


def _status_list(v: Any) -> tuple[int, ...]:
    if v is None:
        return (200,)
    if not isinstance(v, list) or not v:
        raise SecurityError("expected_status must be a non-empty list of integers")
    out: list[int] = []
    for item in v:
        if not isinstance(item, int) or isinstance(item, bool):
            raise SecurityError("expected_status entries must be integers")
        if item < 100 or item > 599:
            raise SecurityError("invalid HTTP status code")
        out.append(item)
    return tuple(out)


def load_config(path: str | Path) -> AppConfig:
    p = Path(path)
    if not p.is_file():
        raise SecurityError("config path is not a file")
    try:
        raw_text = p.read_text(encoding="utf-8")
    except OSError as e:
        raise SecurityError("unable to read config file") from e
    try:
        data: dict[str, Any] = json.loads(raw_text)
    except json.JSONDecodeError as e:
        raise SecurityError("config is not valid JSON") from e
    if not isinstance(data, dict):
        raise SecurityError("config root must be an object")

    version = data.get("version", 1)
    if version != 1:
        raise SecurityError("unsupported config version")

    d = data.get("defaults") or {}
    if not isinstance(d, dict):
        raise SecurityError("defaults must be an object")
    defaults = GlobalDefaults(
        timeout_seconds=_positive_float(d.get("timeout_seconds", 10), "timeout_seconds"),
        interval_seconds=_positive_float(
            d.get("interval_seconds", 60), "interval_seconds", max_v=86400 * 7
        ),
        retries=_nonneg_int(d.get("retries", 2), "retries", max_v=20),
        backoff_base_seconds=_positive_float(
            d.get("backoff_base_seconds", 1), "backoff_base_seconds", max_v=3600
        ),
        max_backoff_seconds=_positive_float(
            d.get("max_backoff_seconds", 60), "max_backoff_seconds", max_v=3600
        ),
        rate_limit_per_minute=_nonneg_int(
            d.get("rate_limit_per_minute", 60), "rate_limit_per_minute", max_v=10_000
        ),
        expected_status=_status_list(d.get("expected_status")),
        json_schema=(
            d.get("json_schema") if isinstance(d.get("json_schema"), dict) else None
        ),
    )

    ep_raw = data.get("endpoints")
    if not isinstance(ep_raw, list) or not ep_raw:
        raise SecurityError("endpoints must be a non-empty array")
    if len(ep_raw) > MAX_CONFIG_ENDPOINTS:
        raise SecurityError("too many endpoints in config")

    endpoints: list[EndpointSpec] = []
    for item in ep_raw:
        if not isinstance(item, dict):
            raise SecurityError("each endpoint must be an object")
        name = validate_endpoint_name(str(item.get("name", "")))
        url = validate_url(str(item.get("url", "")))
        method = str(item.get("method", "GET")).strip().upper()
        if method not in {"GET", "POST", "PUT", "PATCH", "HEAD", "DELETE", "OPTIONS"}:
            raise SecurityError("unsupported HTTP method")
        headers = validate_headers(item.get("headers"))
        body = validate_json_body(item.get("body"))

        js = item.get("json_schema")
        if js is not None and not isinstance(js, dict):
            raise SecurityError("json_schema must be an object or omitted")

        endpoints.append(
            EndpointSpec(
                name=name,
                url=url,
                method=method,
                headers=headers,
                body=body,
                timeout_seconds=_optional_float(item, "timeout_seconds"),
                interval_seconds=_optional_float(item, "interval_seconds"),
                retries=_optional_int(item, "retries"),
                backoff_base_seconds=_optional_float(item, "backoff_base_seconds"),
                max_backoff_seconds=_optional_float(item, "max_backoff_seconds"),
                rate_limit_per_minute=_optional_int(item, "rate_limit_per_minute"),
                expected_status=_status_list(item.get("expected_status"))
                if item.get("expected_status") is not None
                else None,
                json_schema=js if isinstance(js, dict) else None,
            )
        )

    dash = data.get("dashboard") or {}
    if not isinstance(dash, dict):
        raise SecurityError("dashboard must be an object")
    host = str(dash.get("host", "127.0.0.1")).strip()
    if not host or len(host) > 253:
        raise SecurityError("invalid dashboard host")
    port = dash.get("port", 8765)
    if not isinstance(port, int) or isinstance(port, bool) or port < 1 or port > 65535:
        raise SecurityError("dashboard port must be between 1 and 65535")
    dashboard = DashboardConfig(host=host, port=int(port))

    lc = data.get("log") or {}
    if not isinstance(lc, dict):
        raise SecurityError("log must be an object")
    log_file = lc.get("file")
    if log_file is not None:
        if not isinstance(log_file, str) or not log_file.strip():
            raise SecurityError("log file must be a non-empty string when set")
        log_file = log_file.strip()
    level = str(lc.get("level", "INFO")).upper()
    if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        raise SecurityError("invalid log level")
    log_cfg = LogConfig(file=log_file, level=level)

    for schema in [defaults.json_schema, *[e.json_schema for e in endpoints]]:
        if schema is not None:
            try:
                cls = validators.validator_for(schema)
                cls.check_schema(schema)
            except jsonschema_exc.SchemaError as e:
                raise SecurityError("invalid json_schema in config") from e

    return AppConfig(
        version=int(version),
        defaults=defaults,
        endpoints=tuple(endpoints),
        dashboard=dashboard,
        log=log_cfg,
    )
