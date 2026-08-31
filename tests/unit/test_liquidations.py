"""Tests for passive liquidation collection."""
from __future__ import annotations

import json
from decimal import Decimal

import pytest

from src.data.liquidations import (
    LiquidationCollector,
    LiquidationCollectorConfig,
    parse_liquidation_message,
    report_to_dict,
)
from src.data.store import Store

HYPEDEXER_SAMPLE = {
    "type": "liquidation",
    "count": 1,
    "data": [
        {
            "coin": "BTC",
            "fill_px_vwap": 90386.0,
            "liq_dir": "long",
            "mark_px": 90386.0,
            "method": "market",
            "notional_total": 102724.59285999999,
            "size_total": 1.13651,
            "tid": 727728300777327,
            "time": "2025-11-19T15:46:43",
            "time_ms": 1763567203272,
        }
    ],
}


def test_parse_hypedexer_liquidation_message() -> None:
    events = parse_liquidation_message(HYPEDEXER_SAMPLE, source="hypedexer")

    assert len(events) == 1
    assert events[0].timestamp_ms == 1_763_567_203_272
    assert events[0].price == Decimal("90386.0")
    assert events[0].side == "long"
    assert events[0].size == Decimal("1.13651")
    assert events[0].market == "BTC"
    assert events[0].source == "hypedexer"


@pytest.mark.asyncio
async def test_collector_handles_message_by_storing_only_liquidations(tmp_path) -> None:
    with Store(tmp_path / "hype.db") as store:
        collector = LiquidationCollector(store, LiquidationCollectorConfig(source="test-source"))
        inserted = await collector.handle_message(json.dumps(HYPEDEXER_SAMPLE))
        rows = store.read_liquidations(1_763_567_203_272, 1_763_567_203_272)
        report = report_to_dict(store.liquidation_collection_report())

    assert inserted == 1
    assert len(rows) == 1
    assert rows[0].source == "test-source"
    assert report["storage_completeness"] == "complete"
    assert report["readiness_for_future_liquidation_cluster_analysis"] is True
