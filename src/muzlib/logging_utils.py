"""Logging configuration utility for the Muzlib application.

Library code logs through `logger` and never configures logging itself, so
importing muzlib has no side effects. Front-ends decide where logs go, e.g.
the CLI calls `configure_file_logging()`.
"""

import os
import logging

logger = logging.getLogger("muzlib")
logger.addHandler(logging.NullHandler())


def configure_file_logging(log_path: str = os.path.join("logs", "muzlib.log")):
    """
    Writes all Muzlib log messages (DEBUG and above) to a file, overwriting it.

    Args:
        log_path (str, optional): The log file path. Its directory is created
            if needed. Defaults to "logs/muzlib.log" in the working directory.
    """
    log_dir = os.path.dirname(log_path)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)

    handler = logging.FileHandler(log_path, mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
