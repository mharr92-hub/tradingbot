"""Writes a 'last alive' timestamp every N seconds. healthcheck.py reads it."""
from __future__ import annotations

from pathlib import Path


class Heartbeat:
    """Writes a 'last alive' timestamp every N seconds. healthcheck.py reads it."""

    def __init__(self, path: Path, interval_s: int = 30) -> None:
        """Hold heartbeat file path + interval."""
        # TODO
        ...

    def tick(self) -> None:
        """Touch the heartbeat file (update mtime)."""
        # TODO
        ...

    def last_age_s(self) -> float:
        """Seconds since file was last touched."""
        # TODO
        ...

    def is_alive(self, max_age_s: int = 90) -> bool:
        """last_age_s() <= max_age_s."""
        # TODO
        ...


def main() -> int:
    """CLI entrypoint used by Docker HEALTHCHECK. Exits 0 if alive, 1 if stale."""
    # TODO
    ...


if __name__ == "__main__":
    raise SystemExit(main() or 1)
