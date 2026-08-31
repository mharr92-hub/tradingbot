"""CLI entrypoint for offline HYPE range-sweep research."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..data.store import DEFAULT_DB_PATH
from ..research.range_sweep import (
    MAX_SQLITE_INT,
    RangeSweepResearchError,
    run_range_sweep_research,
    write_markdown_report,
    write_ranges_csv,
    write_trades_csv,
)


def main(argv: list[str] | None = None) -> int:
    """Run offline range-sweep research and write CSV/markdown artifacts."""

    parser = argparse.ArgumentParser(description="Run offline HYPE range-sweep research")
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH))
    parser.add_argument("--asset", default="HYPE")
    parser.add_argument("--start", default=None, help="Inclusive UTC date or millisecond timestamp")
    parser.add_argument("--end", default=None, help="Inclusive UTC date or millisecond timestamp")
    parser.add_argument("--ranges-csv", default="data/research/range_sweep_ranges.csv")
    parser.add_argument("--trades-csv", default="data/research/range_sweep_trades.csv")
    parser.add_argument("--report-path", default="docs/HYPE_RANGE_SWEEP_STRATEGY.md")
    args = parser.parse_args(argv)

    try:
        result = run_range_sweep_research(
            Path(args.db_path),
            asset=args.asset,
            start_ms=_parse_time_ms(args.start, 0),
            end_ms=_parse_time_ms(args.end, MAX_SQLITE_INT),
        )
        ranges_csv = write_ranges_csv(result.ranges, args.ranges_csv)
        trades_csv = write_trades_csv(result.trades, args.trades_csv)
        report_path = write_markdown_report(
            result,
            args.report_path,
            ranges_csv_path=ranges_csv,
            trades_csv_path=trades_csv,
        )
    except RangeSweepResearchError as exc:
        print(f"Range-sweep research failed: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(_payload(result, ranges_csv, trades_csv, report_path), sort_keys=True, default=str))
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


def _payload(result: Any, ranges_csv: Path, trades_csv: Path, report_path: Path) -> dict[str, Any]:
    return {
        "asset": result.asset,
        "candidate_trades": len(result.trades),
        "drawdown_r": result.total_stats.max_drawdown_r,
        "long_pf": result.long_stats.profit_factor,
        "ranges_csv": str(ranges_csv),
        "ranges_detected": len(result.ranges),
        "report_path": str(report_path),
        "short_pf": result.short_stats.profit_factor,
        "total_pf": result.total_stats.profit_factor,
        "trades_csv": str(trades_csv),
        "worth_promoting_to_paper": result.worth_promoting_to_paper,
    }


if __name__ == "__main__":
    raise SystemExit(main())
