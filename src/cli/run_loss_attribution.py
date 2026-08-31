"""CLI entrypoint for offline loss attribution (research-only)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ..data.store import DEFAULT_DB_PATH
from ..research.loss_attribution import run_loss_attribution, write_markdown_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run offline loss attribution")
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH))
    parser.add_argument("--asset", default="HYPE")
    parser.add_argument("--report-path", default="docs/FULL_LOSS_ATTRIBUTION.md")
    args = parser.parse_args(argv)

    result = run_loss_attribution(Path(args.db_path), asset=args.asset)
    report_path = write_markdown_report(result, args.report_path)
    print(json.dumps(_payload(result, report_path), sort_keys=True, default=str))
    return 0


def _payload(result: Any, report_path: Path) -> dict[str, Any]:
    return {
        "asset": result.asset,
        "total_trades": result.total_trades,
        "closed_trades": result.closed_trades,
        "open_trades": result.open_trades,
        "realized_pnl_total": str(result.realized_pnl_total),
        "unrealized_pnl_total": str(result.unrealized_pnl_total),
        "biggest_loser": result.headline["biggest_loser"],
        "biggest_winner": result.headline["biggest_winner"],
        "remove_candidate": result.headline["remove_candidate"],
        "enhance_candidate": result.headline["enhance_candidate"],
        "report_path": str(report_path),
    }


if __name__ == "__main__":
    raise SystemExit(main())
