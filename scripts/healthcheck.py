"""Docker HEALTHCHECK target for SQLite and optional heartbeat freshness.

Run with: uv run python scripts/healthcheck.py
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from src.data.store import check_db_health, default_db_path


def _heartbeat_is_fresh(path: Path, max_age_s: int) -> bool:
    age_s = time.time() - path.stat().st_mtime
    return age_s <= max_age_s


def main() -> int:
    """Exit 0 when the DB is healthy and any present heartbeat is fresh."""

    db_path = default_db_path()
    health = check_db_health(db_path)
    if not health.ok:
        missing = ", ".join(health.missing_tables)
        detail = f"; missing tables: {missing}" if missing else ""
        error = f"; error: {health.error}" if health.error else ""
        print(f"DB unhealthy at {db_path}: schema={health.schema_version}{detail}{error}")
        return 1

    heartbeat_env = os.environ.get("HEARTBEAT_PATH")
    if heartbeat_env:
        heartbeat_path = Path(heartbeat_env)
        if heartbeat_path.exists():
            max_age_s = int(os.environ.get("HEARTBEAT_MAX_AGE_S", "90"))
            if not _heartbeat_is_fresh(heartbeat_path, max_age_s):
                print(f"Heartbeat stale at {heartbeat_path}")
                return 1

    print(f"DB healthy at {db_path}: schema={health.schema_version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
