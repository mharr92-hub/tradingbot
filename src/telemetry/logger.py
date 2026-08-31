"""structlog JSON logging with rotation + error_id + trace_id. See ARCHITECTURE.md § 6."""
from __future__ import annotations

from pathlib import Path

import structlog


def configure_logging(level: str, log_dir: Path, retention_days: int) -> None:
    """Configure structlog JSON pipeline + RotatingFileHandler.

    Rotation: 50MB per file, 14 files retained. Retention: 30 days by age.
    Each record carries: ts, level, event, error_id, trace_id, boot_id, module, line.
    """
    # TODO
    ...


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Module-scoped bound logger."""
    # TODO
    ...


def new_error_id() -> str:
    """Generate short ULID-style id attached to error records + Telegram alerts so user can grep."""
    # TODO
    ...
