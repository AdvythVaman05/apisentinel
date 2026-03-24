"""
Structured logging: JSON lines to file, readable stream to console.
"""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from typing import Any


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        extra = getattr(record, "structured", None)
        if isinstance(extra, Mapping):
            payload["data"] = dict(extra)
        return json.dumps(payload, default=_json_default, ensure_ascii=False)


class _ConsoleFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        base = f"{ts} [{record.levelname}] {record.name}: {record.getMessage()}"
        extra = getattr(record, "structured", None)
        if isinstance(extra, Mapping) and extra:
            base += " | " + json.dumps(dict(extra), default=_json_default)
        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)
        return base


def _json_default(obj: Any) -> Any:
    if is_dataclass(obj):
        return asdict(obj)
    if isinstance(obj, set):
        return list(obj)
    raise TypeError(f"Object of type {type(obj)} is not JSON serializable")


def setup_logging(
    *,
    level: str | int = logging.INFO,
    log_file: str | None = None,
    console: bool = True,
) -> logging.Logger:
    """Configure root logger for apisentinel; return package logger."""
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.DEBUG)

    root_level = (
        getattr(logging, level.upper(), logging.INFO) if isinstance(level, str) else level
    )

    pkg = logging.getLogger("apisentinel")
    pkg.setLevel(root_level)
    pkg.propagate = False

    if console:
        ch = logging.StreamHandler(sys.stderr)
        ch.setLevel(root_level)
        ch.setFormatter(_ConsoleFormatter())
        pkg.addHandler(ch)

    if log_file:
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setLevel(root_level)
        fh.setFormatter(_JsonFormatter())
        pkg.addHandler(fh)

    return pkg


def log_structured(
    logger: logging.Logger,
    level: int,
    msg: str,
    **data: Any,
) -> None:
    """Log with optional structured key-value data (no secrets)."""
    logger.log(level, msg, extra={"structured": data})
