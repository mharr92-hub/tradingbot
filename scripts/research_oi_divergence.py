"""Run offline OI divergence research and write report artifacts.

Run with:
    uv run python scripts/research_oi_divergence.py
"""

from __future__ import annotations

from src.cli.run_oi_divergence_research import main

if __name__ == "__main__":
    raise SystemExit(main())
