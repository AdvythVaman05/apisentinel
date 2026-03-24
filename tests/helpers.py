"""Shared pytest helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def write_config(path: Path, data: dict[str, Any]) -> Path:
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def minimal_config_dict(**patch: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "version": 1,
        "log": {"level": "INFO"},
        "dashboard": {"host": "127.0.0.1", "port": 8765},
        "defaults": {
            "timeout_seconds": 5,
            "interval_seconds": 60,
            "retries": 1,
            "backoff_base_seconds": 0.1,
            "max_backoff_seconds": 1,
            "rate_limit_per_minute": 60,
            "expected_status": [200],
        },
        "endpoints": [
            {"name": "Example", "url": "https://example.com/health", "method": "GET"},
        ],
    }
    base.update(patch)
    return base
