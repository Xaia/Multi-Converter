"""
Multi-Converter - Logging utilities
"""
from __future__ import annotations

import logging
from pathlib import Path
from logging.handlers import RotatingFileHandler

APP_NAME = "multi-converter"
LOG_DIR = Path.home() / ".config" / APP_NAME / "logs"
LOG_FILE = LOG_DIR / "app.log"


def get_log_path() -> Path:
    """Return the path to the log file."""
    return LOG_FILE


def get_logger(name: str = "multi_converter") -> logging.Logger:
    """Return a configured logger instance."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    LOG_DIR.mkdir(parents=True, exist_ok=True)

    logger.setLevel(logging.DEBUG)
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(LOG_FILE, maxBytes=2_000_000, backupCount=3)
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    logger.propagate = False

    return logger
