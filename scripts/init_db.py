"""Apply pending SQLite migrations. Idempotent and safe to re-run.

Run with: uv run python scripts/init_db.py
"""
from __future__ import annotations

from src.data.store import default_db_path, initialize_database


def main() -> int:
    """Open DB at DB_PATH, apply migrations, and print the number applied."""

    db_path = default_db_path()
    applied = initialize_database(db_path)
    print(f"Applied {applied} migration(s) to {db_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
