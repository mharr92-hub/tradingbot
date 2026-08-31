"""CLI entrypoint for the long-vs-short attribution study (research-only)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ..data.store import DEFAULT_DB_PATH
from ..research.long_short_attribution import run_long_short_attribution, write_markdown_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run long-vs-short attribution study")
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH))
    parser.add_argument("--asset", default="HYPE")
    parser.add_argument("--report-path", default="docs/LONG_VS_SHORT_ATTRIBUTION.md")
    args = parser.parse_args(argv)

    result = run_long_short_attribution(Path(args.db_path), asset=args.asset)
    report_path = write_markdown_report(result, args.report_path)
    print(json.dumps(_payload(result, report_path), sort_keys=True, default=str))
    return 0


def _payload(result: Any, report_path: Path) -> dict[str, Any]:
    rs = result.return_summary
    return {
        "asset": result.asset,
        "total_trades": result.total_trades,
        "closed_trades": result.closed_trades,
        "long_pf": rs["long_pf"],
        "short_pf": rs["short_pf"],
        "long_only_pf": rs["long_only_pf"],
        "long_only_dd": rs["long_only_dd"],
        "shorts_hurting": rs["shorts_hurting"],
        "report_path": str(report_path),
    }


if __name__ == "__main__":
    raise SystemExit(main())
