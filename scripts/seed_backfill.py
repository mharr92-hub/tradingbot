"""Cold-start REST backfill: HYPE candles/funding + BTC/ETH 1h/4h candles.

Run with: uv run python scripts/seed_backfill.py --days 180
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from src.data.backfill import Backfiller
from src.data.store import Store
from src.exchange.hl_client import HyperliquidClient
from src.exchange.market_data import MarketData


def main() -> int:
    """Parse --days arg, instantiate Backfiller, run all backfills, report rows inserted per table."""
    parser = argparse.ArgumentParser(description="Seed HYPE and BTC/ETH read-only historical candles")
    parser.add_argument("--days", type=int, default=180)
    parser.add_argument("--asset", default=os.environ.get("HL_ASSET", "HYPE"))
    parser.add_argument("--mode", choices=("mainnet", "testnet"), default=os.environ.get("HL_MODE", "mainnet"))
    parser.add_argument("--db-path", default=None)
    args = parser.parse_args()

    client = HyperliquidClient(mode=args.mode)
    market_data = MarketData(client)
    with Store(None if args.db_path is None else Path(args.db_path)) as store:
        counts = Backfiller(market_data, store, args.asset).run(args.days)

    print(json.dumps(counts, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main() or 0)
