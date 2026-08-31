"""Emergency market-close any open position + cancel all orders + HALT.

Run with: uv run python scripts/flatten.py --confirm
"""
from __future__ import annotations


def main() -> int:
    """Require --confirm. Read exchange truth, cancel orders, IOC market-close, journal, set HALT."""
    # TODO: argparse --confirm; use OrderManager.cancel_all + OrderManager.place_market opposite side
    ...


if __name__ == "__main__":
    raise SystemExit(main() or 0)
