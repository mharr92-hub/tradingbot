"""Run offline funding forward-return research and write report artifacts.

Research-only: no trade signals, no strategy/risk/sizing changes, no trading.

Run with:
    uv run python scripts/research_funding.py
"""

from __future__ import annotations

from src.cli.run_funding_research import main

if __name__ == "__main__":
    raise SystemExit(main())
