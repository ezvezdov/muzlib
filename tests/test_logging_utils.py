"""Test suite for the logging configuration utilities."""

import logging

from muzlib import logging_utils


def test_logger_is_silent_by_default():
    """Importing muzlib must not configure logging or create files."""
    assert any(isinstance(h, logging.NullHandler) for h in logging_utils.logger.handlers)


def test_configure_file_logging_writes_to_file(tmp_path):
    """configure_file_logging creates the directory and writes muzlib messages to the file."""
    log_path = tmp_path / "logs" / "muzlib.log"
    logging_utils.configure_file_logging(str(log_path))
    try:
        logging_utils.logger.debug("hello from the test")
    finally:
        handler = logging_utils.logger.handlers[-1]
        logging_utils.logger.removeHandler(handler)
        handler.close()

    assert "hello from the test" in log_path.read_text(encoding="utf-8")
