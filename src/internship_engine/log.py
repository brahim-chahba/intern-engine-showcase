"""Structured logging setup (CLAUDE.md §4: structlog, no bare ``print``).

Call :func:`configure_logging` once at process start (CLI / DAG entrypoint).
Everywhere else just do ``log = get_logger(__name__)`` and log structured events.
"""

from __future__ import annotations

import logging
import sys

import structlog
from structlog.typing import FilteringBoundLogger

_configured = False


class _Stderr:
    """Resolves ``sys.stderr`` at write time, so swapped streams (pytest) never go stale."""

    def write(self, text: str) -> int:
        return sys.stderr.write(text)

    def flush(self) -> None:
        sys.stderr.flush()


def configure_logging(level: str = "INFO", *, json_logs: bool = False) -> None:
    """Configure structlog once. ``json_logs=True`` for machine-readable output."""
    global _configured

    logging.basicConfig(format="%(message)s", level=getattr(logging, level.upper(), logging.INFO))

    # httpx logs each request URL at INFO — those URLs embed secrets (the Telegram bot
    # token, the Discord webhook). Keep them out of logs (incl. CI logs); warnings only.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer() if json_logs else structlog.dev.ConsoleRenderer()
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        # Logs go to stderr; stdout stays for CLI output (lets poll.sh QUIET=1 drop it).
        logger_factory=structlog.PrintLoggerFactory(_Stderr()),  # type: ignore[arg-type]
        cache_logger_on_first_use=True,
    )
    _configured = True


def get_logger(name: str | None = None) -> FilteringBoundLogger:
    """Return a bound logger, configuring with defaults on first use."""
    if not _configured:
        configure_logging()
    logger: FilteringBoundLogger = structlog.get_logger(name)
    return logger
