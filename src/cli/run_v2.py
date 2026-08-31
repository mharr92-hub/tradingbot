"""V2 constitution backtest / research entrypoint. Paper only. No live orders."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ..data.store import DEFAULT_DB_PATH
from ..v2.research import report_to_dict, run_v2_research


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="V2 paper research: books vs REJECTED_GENERIC, 1h+15m with/without flip ablation (no live orders)"
    )
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH))
    parser.add_argument("--inject-quality", action="store_true")
    parser.add_argument(
        "--fixtures",
        action="store_true",
        help="Also evaluate in-repo paper fixtures for a rejection-reason histogram (not historical fills).",
    )
    parser.add_argument("--out", default=None, help="Write JSON report to this path")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    report = run_v2_research(
        db_path=Path(args.db_path),
        inject_quality=args.inject_quality,
        include_fixtures=args.fixtures,
    )
    payload = report_to_dict(report)
    text = json.dumps(payload, sort_keys=True, default=str, indent=2)
    print(text)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    if not args.json:
        print("\nV2 paper report (not live)")
        print(f"  recommendation: {payload['recommendation']} ({payload['recommendation_reason']})")
        print(f"  missing: {payload['missing_data']}")
        print(f"  liquidation_study: {payload['liquidation_study'].get('status', payload['liquidation_study'])}")
        for name, book in payload["books"].items():
            print(f"  {name}: n={book.get('n')} oos_n={(book.get('oos') or {}).get('n')}")
        hist = payload.get("fixture_histogram") or {}
        if hist:
            print(f"  fixture_histogram: {hist.get('counts')} eligible_n={hist.get('eligible_n')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
