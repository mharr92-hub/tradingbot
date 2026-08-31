"""Nightly: SQLite VACUUM + prune logs older than LOG_RETENTION_DAYS.

Run with: uv run python scripts/housekeeping.py
"""
from __future__ import annotations


def main() -> int:
    """VACUUM hype.db; delete logs older than retention; report sizes before/after."""
    # TODO: open db, VACUUM, walk LOG_DIR and unlink files older than retention, print summary
    ...


if __name__ == "__main__":
    raise SystemExit(main() or 0)
