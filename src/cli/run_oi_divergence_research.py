"""CLI entrypoint for offline OI divergence research."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..data.store import DEFAULT_DB_PATH
from ..research.oi_divergence import (
    MAX_SQLITE_INT,
    OIDivergenceResearchError,
    run_oi_divergence_research,
    write_markdown_report,
    write_observations_csv,
)


def main(argv: list[str] | None = None) -> int:
    """Run offline OI divergence research and write CSV/markdown artifacts."""

    parser = argparse.ArgumentParser(description="Run offline OI divergence research")
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH))
    parser.add_argument("--asset", default="HYPE")
    parser.add_argument("--start", default=None, help="Inclusive UTC date or millisecond timestamp")
    parser.add_argument("--end", default=None, help="Inclusive UTC date or millisecond timestamp")
    parser.add_argument("--min-combo-samples", type=int, default=20)
    parser.add_argument("--observations-csv", default="data/research/oi_divergence_observations.csv")
    parser.add_argument("--report-path", default="docs/OI_DIVERGENCE_RESEARCH.md")
    args = parser.parse_args(argv)

    try:
        result = run_oi_divergence_research(
            Path(args.db_path),
            asset=args.asset,
            start_ms=_parse_time_ms(args.start, 0),
            end_ms=_parse_time_ms(args.end, MAX_SQLITE_INT),
            min_combo_samples=args.min_combo_samples,
        )
        csv_path = write_observations_csv(result.observations, args.observations_csv)
        report_path = write_markdown_report(result, args.report_path, observations_csv_path=csv_path)
    except OIDivergenceResearchError as exc:
        print(f"OI divergence research failed: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(_payload(result, csv_path, report_path), sort_keys=True, default=str))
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


def _payload(result: Any, csv_path: Path, report_path: Path) -> dict[str, Any]:
    return {
        "asset": result.asset,
        "classified_sample_count": result.classified_sample_count,
        "edge_evidence": result.edge_evidence,
        "observations_csv": str(csv_path),
        "report_path": str(report_path),
        "sample_count": result.sample_count,
        "unclassified_sample_count": result.unclassified_sample_count,
    }


if __name__ == "__main__":
    raise SystemExit(main())

