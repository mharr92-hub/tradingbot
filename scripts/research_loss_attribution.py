"""Run offline full loss attribution and write the report.

Research-only: no strategy tuning, risk changes, new signals, or trading.

Run with:
    uv run python scripts/research_loss_attribution.py
"""

from __future__ import annotations

from src.cli.run_loss_attribution import main

if __name__ == "__main__":
    raise SystemExit(main())
