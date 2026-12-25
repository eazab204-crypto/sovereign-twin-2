"""Structured logging.

One JSON object per line, with correlation and task identifiers attached from
context variables so a log line can be tied to a ledger event. Secrets are
masked on the way out; a logger never blocks work.
"""

from __future__ import annotations

import contextvars
import json
import logging
import sys
from contextlib import contextmanager
from typing import Any, Iterator

from .clock import SystemClock
from .security.redaction import redact

_correlation: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "st_correlation_id", default=None
)
_task: contextvars.ContextVar[str | None] = contextvars.ContextVar("st_task_id", default=None)

_RESERVED = {
    "name",
    "msg",
    "args",
    "levelname",
    "levelno",
    "pathname",
    "filename",
    "module",
    "exc_info",
    "exc_text",
    "stack_info",
    "lineno",
    "funcName",
    "created",
    "msecs",
    "relativeCreated",
    "thread",
    "threadName",
    "processName",
    "process",
    "taskName",
}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": SystemClock().now().isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        correlation = _correlation.get()
        if correlation:
            payload["correlation_id"] = correlation
        task_id = _task.get()
        if task_id:
            payload["task_id"] = task_id
        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(redact(payload), default=str, ensure_ascii=False)


def configure(level: str = "INFO", stream=None) -> None:
    """Configure the ``st`` logger tree once. Idempotent."""

    logger = logging.getLogger("st")
    logger.setLevel(level)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)
    logger.propagate = False


def get_logger(name: str) -> logging.Logger:
    if not logging.getLogger("st").handlers:
        configure()
    return logging.getLogger(f"st.{name}")


@contextmanager
def bind(correlation_id: str | None = None, task_id: str | None = None) -> Iterator[None]:
    """Attach identifiers to every log line inside the block."""

    corr_token = _correlation.set(correlation_id) if correlation_id else None
    task_token = _task.set(task_id) if task_id else None
    try:
        yield
    finally:
        if corr_token is not None:
            _correlation.reset(corr_token)
        if task_token is not None:
            _task.reset(task_token)
