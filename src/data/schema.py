"""Compatibility wrappers for SQLite schema helpers.

The migration runner lives in ``src.data.store`` so Store, scripts, and CLI all
use the same connection and migration behavior.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .store import (
    MIGRATIONS_DIR,
    SCHEMA_VERSION,
    apply_migrations,
    configure_connection,
    current_version,
)

__all__ = [
    "MIGRATIONS_DIR",
    "SCHEMA_VERSION",
    "apply_migrations",
    "configure_connection",
    "current_version",
    "_configure_connection",
]


def _configure_connection(conn: sqlite3.Connection) -> None:
    """Backward-compatible private helper used by older scaffold code."""

    configure_connection(conn)


def _ensure_migrations_table(conn: sqlite3.Connection) -> None:
    """Backward-compatible helper retained for imports in early scaffold code."""

    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version INTEGER PRIMARY KEY, applied_ts INTEGER NOT NULL)"
    )


def migrations_dir() -> Path:
    """Return the project migrations directory."""

    return MIGRATIONS_DIR
