#!/usr/bin/env python3
"""
Code Raptor — Structured Logging System

Adapted from raptor-main/core/logging.py (Gadi Evron et al., MIT License).
Provides comprehensive logging with both human-readable console output
and machine-parsable JSON audit trails.
"""

import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

from core.config import PlatformConfig


class JSONFormatter(logging.Formatter):
    """Format log records as JSON for structured logging."""

    def format(self, record: logging.LogRecord) -> str:
        log_obj: Dict[str, Any] = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "logger": record.name,
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
            "message": record.getMessage(),
        }
        if record.exc_info:
            log_obj["exception"] = self.formatException(record.exc_info)
        for attr in ("job_id", "tool", "duration", "stage"):
            if hasattr(record, attr):
                log_obj[attr] = getattr(record, attr)
        return json.dumps(log_obj)


class PlatformLogger:
    """
    Centralized singleton logger for the Code Raptor platform.

    Provides both console and file logging with structured JSON output
    for audit trails.
    """

    _instance: Optional["PlatformLogger"] = None
    _initialized: bool = False

    def __new__(cls) -> "PlatformLogger":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        if PlatformLogger._initialized:
            return

        self.logger = logging.getLogger("code-raptor")
        self.logger.setLevel(logging.DEBUG)
        self.logger.propagate = False

        PlatformConfig.ensure_directories()

        # Console handler
        console_handler = logging.StreamHandler(sys.stderr)
        console_handler.setLevel(logging.INFO)
        console_handler.setFormatter(
            logging.Formatter(PlatformConfig.LOG_FORMAT_CONSOLE)
        )
        self.logger.addHandler(console_handler)

        # File handler with JSON
        log_file = PlatformConfig.LOG_DIR / f"code_raptor_{int(time.time())}.jsonl"
        file_handler = logging.FileHandler(log_file)
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(JSONFormatter())
        self.logger.addHandler(file_handler)

        PlatformLogger._initialized = True
        self.info(f"Code Raptor logging initialized — audit trail: {log_file}")

    def debug(self, message: str, **kwargs: Any) -> None:
        exc_info = kwargs.pop("exc_info", False)
        self.logger.debug(message, extra=kwargs, exc_info=exc_info)

    def info(self, message: str, **kwargs: Any) -> None:
        exc_info = kwargs.pop("exc_info", False)
        self.logger.info(message, extra=kwargs, exc_info=exc_info)

    def warning(self, message: str, **kwargs: Any) -> None:
        exc_info = kwargs.pop("exc_info", False)
        self.logger.warning(message, extra=kwargs, exc_info=exc_info)

    def error(self, message: str, **kwargs: Any) -> None:
        exc_info = kwargs.pop("exc_info", False)
        self.logger.error(message, extra=kwargs, exc_info=exc_info)

    def critical(self, message: str, **kwargs: Any) -> None:
        exc_info = kwargs.pop("exc_info", False)
        self.logger.critical(message, extra=kwargs, exc_info=exc_info)

    def log_job_start(self, job_id: str, tool: str, arguments: Dict[str, Any]) -> None:
        self.info(f"Job started: {tool}", job_id=job_id, tool=tool)

    def log_job_complete(
        self, job_id: str, tool: str, status: str, duration: float
    ) -> None:
        self.info(
            f"Job completed: {tool} ({status})",
            job_id=job_id,
            tool=tool,
            duration=duration,
        )

    def log_stage(self, stage: str, status: str, duration_ms: int) -> None:
        self.info(f"Stage {stage}: {status} ({duration_ms}ms)", stage=stage)


def get_logger() -> PlatformLogger:
    """Get the global platform logger instance."""
    return PlatformLogger()
