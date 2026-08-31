"""Run the long-vs-short attribution study and write the report.

Research-only: no strategy tuning, code changes, or trading.

Run with:
    uv run python scripts/research_long_short_attribution.py
"""

from __future__ import annotations

from src.cli.run_long_short_attribution import main

if __name__ == "__main__":
    raise SystemExit(main())
