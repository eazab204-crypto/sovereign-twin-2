"""Structured logging with a redaction pass.

Redaction runs as a processor, so it applies to every event regardless of
call site. Keys that normally hold credentials are masked, and long opaque
strings that look like API keys are truncated.
"""

from __future__ import annotations

import logging
import re
import sys
from typing import Any

import structlog

_SECRET_KEY = re.compile(r"(password|passwd|secret|token|api[_-]?key|authorization|credential|cookie)", re.I)
_SECRET_VALUE = re.compile(r"\b(AQ\.[A-Za-z0-9_\-]{10,}|sk-[A-Za-z0-9]{10,}|gh[pousr]_[A-Za-z0-9]{10,}|AIza[A-Za-z0-9_\-]{20,})")


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        if _SECRET_VALUE.search(value):
            return _SECRET_VALUE.sub("[REDACTED]", value)
        return value
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if _SECRET_KEY.search(str(k)) else _redact_value(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_redact_value(v) for v in value)
    return value


def redaction_processor(_logger: Any, _name: str, event_dict: dict) -> dict:
    return _redact_value(dict(event_dict))


def configure_logging(level: str = "INFO", *, json_output: bool = True) -> None:
    """Configure structlog once, idempotently."""
    numeric = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", stream=sys.stderr, level=numeric)
    renderer = structlog.processors.JSONRenderer() if json_output else structlog.dev.ConsoleRenderer()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            redaction_processor,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str = "sovereign_twin"):
    return structlog.get_logger(name)
