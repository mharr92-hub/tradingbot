"""CLI for the passive liquidation collector."""
from __future__ import annotations

import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..data.liquidations import (
    DEFAULT_LIQUIDATION_SOURCE,
    DEFAULT_LIQUIDATION_WS_URL,
    LiquidationCollectorConfig,
    collect_liquidations,
    report_to_dict,
)
from ..data.store import Store


def main(argv: list[str] | None = None) -> int:
    """Parse CLI args, run collection, and print the storage report."""

    parser = argparse.ArgumentParser(description="Collect liquidation events without trading or analysis")
    parser.add_argument("--duration-seconds", type=int, default=0, help="0 means run until stopped")
    parser.add_argument("--db-path", default=None)
    parser.add_argument("--ws-url", default=None, help=f"default: {DEFAULT_LIQUIDATION_WS_URL}")
    parser.add_argument("--source", default=None, help=f"default: {DEFAULT_LIQUIDATION_SOURCE}")
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--min-notional-usd", default=None)
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args(argv)

    db_path = None if args.db_path is None else Path(args.db_path)
    if args.report_only:
        with Store(db_path) as store:
            print(json.dumps(report_to_dict(store.liquidation_collection_report()), sort_keys=True, indent=2))
        return 0

    try:
        config = _config_from_args(args)
    except ValueError as exc:
        print(str(exc))
        return 2
    if config.source == DEFAULT_LIQUIDATION_SOURCE and not config.api_key:
        print("HYPEDEXER_API_KEY or LIQUIDATION_API_KEY is required for the default HypeDexer source")
        return 2

    report = collect_liquidations(
        duration_seconds=None if args.duration_seconds <= 0 else args.duration_seconds,
        db_path=db_path,
        config=config,
    )
    print(json.dumps(report_to_dict(report), sort_keys=True, indent=2))
    return 0


def _config_from_args(args: argparse.Namespace) -> LiquidationCollectorConfig:
    config = LiquidationCollectorConfig.from_env()
    amount_dollars = config.amount_dollars
    if args.min_notional_usd is not None:
        try:
            amount_dollars = Decimal(str(args.min_notional_usd))
        except InvalidOperation as exc:
            raise ValueError("--min-notional-usd must be numeric") from exc

    return LiquidationCollectorConfig(
        ws_url=args.ws_url or config.ws_url,
        source=args.source or config.source,
        api_key=args.api_key or config.api_key,
        amount_dollars=amount_dollars,
        heartbeat_timeout_s=config.heartbeat_timeout_s,
        reconnect_initial_s=config.reconnect_initial_s,
        reconnect_max_s=config.reconnect_max_s,
    )


if __name__ == "__main__":
    raise SystemExit(main())
