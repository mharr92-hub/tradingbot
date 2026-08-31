"""Research-book backtest entrypoint. Paper only. No live orders."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..backtest.books import RESEARCH_BOOKS, BookBacktest, BookReport
from ..backtest.costs import CostsConfig
from ..data.store import DEFAULT_DB_PATH
from ..research.books.rejected_generic import HISTORICAL_NOTE, STATUS


def main(argv: list[str] | None = None) -> int:
    """Run one research book or a combined paper report."""

    parser = argparse.ArgumentParser(
        description="Python source-of-truth backtest for BTC_LONG / HYPE_LONG / ALT_SHORT (paper only)"
    )
    parser.add_argument("--book", choices=(*RESEARCH_BOOKS, "all"), default=None)
    parser.add_argument(
        "--all", action="store_true", help="Run all three books separately (not a live portfolio)"
    )
    parser.add_argument("--config", default="config/strategy.yaml")
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH))
    parser.add_argument("--start", default=None)
    parser.add_argument("--end", default=None)
    parser.add_argument(
        "--inject-quality",
        action="store_true",
        help="Fixture/debug only: attach conservative spread/slippage/funding. Default is fail-closed.",
    )
    parser.add_argument("--walk-forward", action="store_true")
    parser.add_argument("--out", default=None, help="Write JSON report to this path")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    book = "all" if args.all or args.book is None or args.book == "all" else args.book
    runner = BookBacktest(args.config)
    costs = CostsConfig()
    start_ms = _parse_time_ms(args.start, 0)
    end_ms = _parse_time_ms(args.end, 2**63 - 1)
    db_path = Path(args.db_path)

    if book == "all":
        reports = runner.run_all(
            db_path=db_path,
            start_ms=start_ms,
            end_ms=end_ms,
            costs=costs,
            inject_quality=args.inject_quality,
        )
        payload = {
            "paper_only": True,
            "live_execution": False,
            "books_enabled_by_default": False,
            "rejected_generic": {"status": STATUS, "note": HISTORICAL_NOTE},
            "books": {name: _payload(report) for name, report in reports.items()},
        }
    else:
        report = runner.run(
            book,
            db_path=db_path,
            start_ms=start_ms,
            end_ms=end_ms,
            costs=costs,
            inject_quality=args.inject_quality,
            walk_forward=args.walk_forward,
        )
        payload = _payload(report)

    text = json.dumps(payload, sort_keys=True, default=str, indent=2)
    print(text)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    if not args.json:
        _print_human(payload)
    return 0


def _payload(report: BookReport) -> dict[str, Any]:
    net = sum((trade.net_pnl for trade in report.trades), Decimal("0"))
    return {
        "book": report.book,
        "asset": report.asset,
        "paper_only": report.paper_only,
        "enabled_by_default": report.enabled_by_default,
        "message": report.message,
        "missing_data": report.missing_data,
        "candidate_count": report.candidate_count,
        "quality_blocked": report.quality_blocked,
        "n": report.metrics.get("n", len(report.trades)),
        "metrics": report.metrics,
        "baselines": report.baselines,
        "is_metrics": report.is_metrics,
        "oos_metrics": report.oos_metrics,
        "regime_splits": report.regime_splits,
        "walk_forward": report.walk_forward,
        "net_pnl": str(net),
        "trades": len(report.trades),
        "extra": report.extra,
    }


def _print_human(payload: dict[str, Any]) -> None:
    if "books" in payload:
        print("\nCombined paper report (research only; books not ON as a live portfolio)")
        print(f"Rejected generic: {payload['rejected_generic']['status']}")
        for name, book in payload["books"].items():
            print(
                f"  {name}: n={book.get('n', 0)} "
                f"PF={book.get('metrics', {}).get('profit_factor', 0)} "
                f"missing={book.get('missing_data')}"
            )
        return
    print(
        f"\n{payload.get('book')} n={payload.get('n')} "
        f"PF={payload.get('metrics', {}).get('profit_factor')} "
        f"missing={payload.get('missing_data')}"
    )


def _parse_time_ms(value: str | None, default: int) -> int:
    if value is None:
        return default
    text = value.strip()
    if not text:
        return default
    if text.isdigit():
        return int(text)
    return int(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp() * 1000)


if __name__ == "__main__":
    sys.exit(main())
