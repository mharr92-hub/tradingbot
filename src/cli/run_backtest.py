"""Backtest entrypoint."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..backtest.costs import CostsConfig
from ..backtest.engine import Backtest, BacktestDataError
from ..data.store import DEFAULT_DB_PATH


def main(argv: list[str] | None = None) -> int:
    """Run the existing project backtest engine and print metrics."""

    parser = argparse.ArgumentParser(description="Run the project backtest engine")
    parser.add_argument("--config", default="config/strategy.yaml")
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH))
    parser.add_argument("--start", default=None, help="Inclusive UTC date or millisecond timestamp")
    parser.add_argument("--end", default=None, help="Inclusive UTC date or millisecond timestamp")
    parser.add_argument("--configs", default=None, help="Accepted for README/Makefile compatibility")
    args = parser.parse_args(argv)

    try:
        result = Backtest(args.config).run(
            Path(args.db_path),
            _parse_time_ms(args.start, 0),
            _parse_time_ms(args.end, 2**63 - 1),
            CostsConfig(),
        )
    except BacktestDataError as exc:
        print(f"Backtest failed: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(_payload(result), sort_keys=True, default=str))
    return 0


def _parse_time_ms(value: str | None, default: int) -> int:
    if value is None:
        return default
    text = value.strip()
    if not text:
        return default
    if text.isdigit():
        return int(text)
    return int(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp() * 1000)


def _payload(result: Any) -> dict[str, Any]:
    trades = result.trades
    net_pnl = sum((trade.net_pnl for trade in trades), Decimal("0"))
    return {
        "message": result.message,
        "metrics": result.metrics,
        "metrics_by_regime": result.metrics_by_regime,
        "metrics_by_side": result.metrics_by_side,
        "net_pnl": str(net_pnl),
        "net_return": float(net_pnl / Decimal("10000")),
        "short_trades": sum(1 for trade in trades if trade.side == "short"),
        "long_trades": sum(1 for trade in trades if trade.side == "long"),
        "trades": len(trades),
        "timeframe_stack": result.timeframe_stack,
    }


if __name__ == "__main__":
    sys.exit(main())
