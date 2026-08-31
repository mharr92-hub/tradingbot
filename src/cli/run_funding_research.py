"""CLI entrypoint for offline funding forward-return research (research-only)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from ..data.store import DEFAULT_DB_PATH
from ..research.funding_research import (
    FundingResearchError,
    run_funding_research,
    write_markdown_report,
    write_observations_csv,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run offline funding forward-return research")
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH))
    parser.add_argument("--asset", default="HYPE")
    parser.add_argument("--observations-csv", default="data/research/funding_observations.csv")
    parser.add_argument("--report-path", default="docs/FUNDING_RESEARCH.md")
    args = parser.parse_args(argv)

    try:
        result = run_funding_research(Path(args.db_path), asset=args.asset)
        csv_path = write_observations_csv(result.anchors, args.observations_csv)
        report_path = write_markdown_report(result, args.report_path, observations_csv_path=csv_path)
    except FundingResearchError as exc:
        print(f"Funding research failed: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(_payload(result, csv_path, report_path), sort_keys=True, default=str))
    return 0


def _payload(result: Any, csv_path: Path, report_path: Path) -> dict[str, Any]:
    best = result.best
    return {
        "asset": result.asset,
        "edge_evidence": result.edge_evidence,
        "edge_detail": result.edge_detail,
        "best_state": None if best is None else best.state,
        "best_horizon": None if best is None else best.horizon,
        "best_mean_bps": None if best is None else round(best.mean * 10_000, 3),
        "best_excess_bps": None if best is None else round(best.excess_vs_baseline * 10_000, 3),
        "best_win_rate": None if best is None else round(best.win_rate, 2),
        "best_count": None if best is None else best.count,
        "best_episodes": None if best is None else best.episodes,
        "best_t_stat": None if best is None else round(best.t_stat, 3),
        "observations_csv": str(csv_path),
        "report_path": str(report_path),
    }


if __name__ == "__main__":
    raise SystemExit(main())
