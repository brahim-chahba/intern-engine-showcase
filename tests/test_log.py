"""Structured logging configures and returns a usable bound logger."""

from __future__ import annotations

import pytest

from internship_engine.log import configure_logging, get_logger


def test_get_logger_returns_bound_logger() -> None:
    configure_logging(level="INFO")
    log = get_logger("test")
    # Should not raise; structlog accepts structured key/values.
    log.info("hello", key="value")


def test_configure_logging_json_mode() -> None:
    configure_logging(level="DEBUG", json_logs=True)
    log = get_logger()
    log.debug("structured", run_id=1)


def test_logs_go_to_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(level="INFO")
    get_logger("t").warning("source_failed", source="x")
    out, err = capsys.readouterr()
    assert "source_failed" in err and out == ""
