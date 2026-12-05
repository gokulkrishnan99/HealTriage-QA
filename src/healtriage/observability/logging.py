"""Structured logging setup built on structlog with stdio-safe stderr routing."""

from __future__ import annotations

import logging
import os
import sys
from typing import Any

import structlog

_USE_STDERR: bool = os.getenv("HEALTRIAGE_LOG_STDERR", "").strip().lower() in {"1", "true", "yes"}


class _DynamicPrintLogger:
    """Delegate print logging to stderr when MCP stdio mode is active, else stdout."""

    def msg(self, message: str) -> None:
        stream = sys.stderr if _USE_STDERR else sys.stdout
        print(message, file=stream, flush=True)

    log = debug = info = warn = warning = err = error = fatal = critical = exception = msg


class _DynamicPrintLoggerFactory:
    def __call__(self, *args: Any) -> _DynamicPrintLogger:
        return _DynamicPrintLogger()


def set_log_stderr(enabled: bool = True) -> None:
    """Switch active log destination (used by ``healtriage-mcp`` stdio transport)."""
    global _USE_STDERR
    _USE_STDERR = enabled


def configure_logging(
    json_logs: bool = False,
    log_level: str = "INFO",
    *,
    use_stderr: bool | None = None,
) -> None:
    """Configure stdlib + structlog processors for CLI and service runs."""
    if use_stderr is not None:
        set_log_stderr(use_stderr)
    stream = sys.stderr if _USE_STDERR else sys.stdout
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(
        format="%(message)s",
        stream=stream,
        level=level,
        force=True,
    )

    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer()
        if json_logs
        else structlog.dev.ConsoleRenderer(colors=False)
    )

    structlog.configure(
        processors=[*shared_processors, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=_DynamicPrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )


def get_logger(name: str, **initial_context: Any) -> Any:
    """Return a bound structlog logger tagged with component name."""
    if not structlog.is_configured():
        configure_logging()
    logger = structlog.get_logger(name)
    return logger.bind(component=name, **initial_context)
