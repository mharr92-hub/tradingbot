"""Run the passive liquidation collector or print the collection report.

Run with:
    uv run python scripts/collect_liquidations.py --duration-seconds 300
"""
from __future__ import annotations

from src.cli.run_liquidation_collector import main

if __name__ == "__main__":
    raise SystemExit(main())
