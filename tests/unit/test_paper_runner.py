"""Unit tests for paper-mode dry-run safety helpers."""

from __future__ import annotations

import json
import logging
from decimal import Decimal
from types import SimpleNamespace

import pytest

from src.cli.run_paper import (
    CHECKPOINT_SCHEMA_VERSION,
    KILL_SWITCH_TRIPPED,
    MARKET_QUALITY_MISSING,
    MARKET_QUALITY_UNSAFE,
    NO_MARKET_DATA_EVALUATIONS,
    MarketQualityState,
    PaperRunSummary,
    _apply_foundation_data_to_snapshot,
    _apply_market_data_health_guard,
    _apply_market_quality_to_snapshot,
    _foundation_data_snapshot,
    _handle_market_data_task_result,
    _latest_feature_regime_index,
    _liquidation_collector_status,
    _load_checkpoint,
    _plan_trade,
    _record_rest_fallback_candles,
    _summary_dict,
    _warm_readonly_candles,
    _write_checkpoint,
    assert_paper_order_safety,
    build_execution_plan_payload,
    build_signal_evaluation_payload,
    confidence_statistics_from_payloads,
    signal_statistics_report_markdown,
)
from src.data.store import LiquidationEvent, OIPoint, Store
from src.exchange.market_data import BookLevel, BookSnapshot, Candle, FundingPoint
from src.signals.filters import SignalDecision, TPLevel


def test_paper_order_safety_refuses_real_order_calls() -> None:
    assert assert_paper_order_safety() is True


def test_paper_summary_defaults_to_zero_orders() -> None:
    summary = PaperRunSummary(started=True, completed=True)

    assert summary.orders_placed == 0
    assert summary.signals_observed == 0
    assert summary.planned_trades == 0
    assert summary.candles_by_interval == {}
    assert summary.rejected_signals == {}
    assert summary.risk_blocks == {}


def test_paper_checkpoint_records_resume_state(tmp_path) -> None:
    checkpoint_path = tmp_path / "paper_checkpoint.json"
    summary = PaperRunSummary(started=True, mode="mainnet", duration_seconds=60)
    summary.checkpoint_path = checkpoint_path
    summary.checkpoint_started_at_ms = 1_000
    summary.last_journal_id = 42
    summary.feed_health = "evaluating"
    summary.last_market_event_at = 1_100
    summary.last_candle_event_at = 1_200
    summary.last_reconnect_error = "ConnectionError: mock"
    summary.reconnects = 2
    summary.ws_subscribed_confirmed = True
    summary.rest_warmup_ok = True
    summary.source_counts = {"WS_TRADE_AGGREGATION": 3}

    _write_checkpoint(summary, "running")

    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    assert checkpoint["event_schema"] == CHECKPOINT_SCHEMA_VERSION
    assert checkpoint["status"] == "running"
    assert checkpoint["resume_available"] is True
    assert checkpoint["last_journal_id"] == 42
    assert checkpoint["summary"]["orders_placed"] == 0
    assert checkpoint["feed_health"] == "evaluating"
    assert checkpoint["last_market_event_at"] == 1_100
    assert checkpoint["last_candle_event_at"] == 1_200
    assert checkpoint["last_reconnect_error"] == "ConnectionError: mock"
    assert checkpoint["reconnect_count"] == 2
    assert checkpoint["ws_subscribed_confirmed"] is True
    assert checkpoint["rest_warmup_ok"] is True
    assert checkpoint["rest_fallback_ok"] is None
    assert checkpoint["last_rest_fallback_error"] is None
    assert checkpoint["source_counts"] == {"WS_TRADE_AGGREGATION": 3}

    resumed = PaperRunSummary(started=True, completed=True, mode="mainnet", duration_seconds=30)
    resumed.checkpoint_path = checkpoint_path
    resumed.checkpoint_started_at_ms = 2_000
    resumed.checkpoint_previous = _load_checkpoint(checkpoint_path)
    _write_checkpoint(resumed, "completed")

    resumed_checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    assert resumed_checkpoint["status"] == "completed"
    assert resumed_checkpoint["resume_available"] is False
    assert resumed_checkpoint["resumed_from_checkpoint"] is True
    assert resumed_checkpoint["previous_checkpoint"]["last_journal_id"] == 42


def test_market_data_guard_fails_60_minute_run_with_zero_evaluations(caplog) -> None:
    summary = PaperRunSummary(started=True, duration_seconds=60 * 60)
    summary.reconnects = 4
    summary.last_reconnect_error = "ConnectionError: mock disconnect"

    with caplog.at_level(logging.ERROR, logger="hype.paper"):
        _apply_market_data_health_guard(summary)

    assert summary.feed_health == NO_MARKET_DATA_EVALUATIONS
    assert any(error.startswith(NO_MARKET_DATA_EVALUATIONS) for error in summary.errors)
    assert "Paper no-data guard failed" in caplog.text
    assert "closed_5m_evaluations=0" in caplog.text


def test_market_data_guard_allows_healthy_60_minute_run_with_evaluations() -> None:
    summary = PaperRunSummary(started=True, duration_seconds=60 * 60)
    summary.candle_events = 1

    _apply_market_data_health_guard(summary)

    assert summary.errors == []
    assert summary.feed_health == "starting"


def test_healthy_websocket_with_rest_fallback_warning_passes_health(caplog) -> None:
    summary = PaperRunSummary(started=True, duration_seconds=60 * 60)
    summary.candle_events = 12
    summary.ws_subscribed_confirmed = True

    with caplog.at_level(logging.WARNING, logger="hype.paper"):
        _handle_market_data_task_result(
            summary,
            "REST_FALLBACK",
            ValueError("no valid fallback candles returned"),
            endpoint="https://api.hyperliquid.xyz",
            asset="HYPE",
            timeframe="5m",
        )
        _apply_market_data_health_guard(summary)

    assert summary.errors == []
    assert summary.rest_fallback_ok is False
    assert summary.last_rest_fallback_error == "ValueError: no valid fallback candles returned"
    assert "treating as non-fatal" in caplog.text
    assert "endpoint=https://api.hyperliquid.xyz" in caplog.text
    assert "asset=HYPE" in caplog.text
    assert "timeframe=5m" in caplog.text
    assert "IndexError" not in caplog.text


def test_unhealthy_websocket_with_rest_fallback_failure_fails_health() -> None:
    summary = PaperRunSummary(started=True, duration_seconds=60 * 60)
    summary.ws_subscribed_confirmed = False

    _handle_market_data_task_result(
        summary,
        "REST_FALLBACK",
        ValueError("no valid fallback candles returned"),
        endpoint="https://api.hyperliquid.xyz",
        asset="HYPE",
        timeframe="5m",
    )
    _apply_market_data_health_guard(summary)

    assert summary.rest_fallback_ok is False
    assert summary.last_rest_fallback_error == "ValueError: no valid fallback candles returned"
    assert any(error.startswith(NO_MARKET_DATA_EVALUATIONS) for error in summary.errors)


def test_regime_index_guard_skips_empty_regimes(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="hype.paper"):
        index = _latest_feature_regime_index({"close": [Decimal("1"), Decimal("2")]}, [])

    assert index is None
    assert "FEATURE_LENGTH_MISMATCH" in caplog.text
    assert "close_len=2" in caplog.text
    assert "regimes_len=0" in caplog.text


def test_regime_index_guard_skips_shorter_regime_series(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="hype.paper"):
        index = _latest_feature_regime_index(
            {"close": [Decimal("1"), Decimal("2"), Decimal("3")]},
            ["BULL", "BULL"],
        )

    assert index is None
    assert "FEATURE_LENGTH_MISMATCH" in caplog.text
    assert "close_len=3" in caplog.text
    assert "regimes_len=2" in caplog.text


def test_regime_index_guard_allows_matching_lengths(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="hype.paper"):
        index = _latest_feature_regime_index(
            {"close": [Decimal("1"), Decimal("2"), Decimal("3")]},
            ["BULL", "CHOP", "BEAR"],
        )

    assert index == 2
    assert "FEATURE_LENGTH_MISMATCH" not in caplog.text


@pytest.mark.parametrize(
    ("field", "expected_reason"),
    (
        ("spread_bps", MARKET_QUALITY_MISSING),
        ("slippage_est_bps", MARKET_QUALITY_MISSING),
        ("funding", MARKET_QUALITY_MISSING),
    ),
)
def test_market_quality_missing_fields_block_plan_and_journal(
    tmp_path, field: str, expected_reason: str
) -> None:
    snapshot = _market_quality_snapshot()
    snapshot.pop(field)

    summary, payload, trade_count = _run_plan_case(tmp_path, snapshot)

    assert summary.planned_trades == 0
    assert summary.orders_placed == 0
    assert trade_count == 0
    assert payload["reason"] == expected_reason
    assert field in payload["missing_fields"]
    assert payload["orders_placed"] == 0
    assert payload["candidate_confidence_score"] == 100.0
    assert payload["final_confidence_score"] == 100.0
    assert "snapshot_json" in payload


@pytest.mark.parametrize(
    ("updates", "unsafe_field"),
    (
        ({"spread_bps": "8"}, "spread_bps"),
        ({"slippage_est_bps": "21"}, "slippage_est_bps"),
        ({"funding": "0.001"}, "funding"),
    ),
)
def test_market_quality_unsafe_values_block_plan_and_journal(
    tmp_path,
    updates: dict[str, str],
    unsafe_field: str,
) -> None:
    snapshot = _market_quality_snapshot(**updates)

    summary, payload, trade_count = _run_plan_case(tmp_path, snapshot)

    assert summary.planned_trades == 0
    assert summary.orders_placed == 0
    assert trade_count == 0
    assert payload["reason"] == MARKET_QUALITY_UNSAFE
    assert unsafe_field in payload["unsafe_fields"]
    assert unsafe_field in payload["unsafe_field_details"]
    assert payload["final_confidence_score"] == 100.0


def test_market_quality_unsafe_short_funding_blocks_plan_and_journal(tmp_path) -> None:
    snapshot = _market_quality_snapshot(funding="-0.0001", asset="SOL", x_signal_active=True)

    summary, payload, trade_count = _run_plan_case(
        tmp_path, snapshot, side="short", regime="BEAR", asset="SOL", extra={"x_signal_active": True}
    )

    assert summary.planned_trades == 0
    assert summary.orders_placed == 0
    assert trade_count == 0
    assert payload["reason"] == MARKET_QUALITY_UNSAFE
    assert "funding" in payload["unsafe_fields"]


def test_market_quality_kill_switch_blocks_plan_and_journal(monkeypatch, tmp_path) -> None:
    class TrippedKillSwitch:
        def __init__(self, cfg: dict[str, object]) -> None:
            self.cfg = cfg

        def any_tripped(self, ctx: dict[str, object]) -> str:
            return "heartbeat"

    monkeypatch.setattr("src.cli.run_paper.KillSwitch", TrippedKillSwitch)

    summary, payload, trade_count = _run_plan_case(tmp_path, _market_quality_snapshot())

    assert summary.planned_trades == 0
    assert summary.orders_placed == 0
    assert trade_count == 0
    assert payload["reason"] == KILL_SWITCH_TRIPPED
    assert payload["kill_switch_reasons"] == ["heartbeat"]
    assert payload["candidate_confidence_score"] == 100.0
    assert payload["final_confidence_score"] == 100.0


def test_hype_short_plan_rejected_by_direction_policy(tmp_path) -> None:
    summary, payload, trade_count = _run_plan_case(
        tmp_path, _market_quality_snapshot(), side="short", regime="BEAR"
    )

    assert summary.planned_trades == 0
    assert summary.orders_placed == 0
    assert trade_count == 0
    assert payload["reason"] == "hype_short_forbidden"
    assert summary.risk_blocks["direction_policy:hype_short_forbidden"] == 1


def test_market_quality_valid_allows_plan_and_no_orders(tmp_path) -> None:
    summary, payload, trade_count = _run_plan_case(tmp_path, _market_quality_snapshot())

    assert summary.planned_trades == 1
    assert summary.orders_placed == 0
    assert trade_count == 1
    assert payload["final_decision"] == "planned_trade"
    assert payload["orders_placed"] == 0


def test_market_quality_snapshot_populates_l2_and_funding() -> None:
    state = MarketQualityState(
        book=_book(),
        book_source="WS_L2_BOOK",
        funding=Decimal("0.0001"),
        funding_ts_ms=1_700_000_000_000,
        funding_source="WS_ACTIVE_ASSET_CTX",
    )

    snapshot = _apply_market_quality_to_snapshot(
        _snapshot(),
        state,
        "long",
        _market_quality_cfg(),
        now_ms=1_700_000_000_500,
    )

    assert snapshot["best_bid"] == Decimal("99")
    assert snapshot["best_ask"] == Decimal("101")
    assert snapshot["mid"] == Decimal("100")
    assert snapshot["spread_bps"] == Decimal("200")
    assert snapshot["slippage_est_bps"] is not None
    assert snapshot["slippage_est_bps"] > 0
    assert snapshot["funding"] == Decimal("0.0001")
    assert snapshot["top_depth_usd"] == Decimal("1929")
    assert snapshot["market_quality"]["slippage_probe_notional_usd"] == "1000"
    assert snapshot["market_quality"]["slippage_estimation"] == "l2_depth_quote_notional_probe"
    assert snapshot["market_quality"]["book_source"] == "WS_L2_BOOK"
    assert snapshot["market_quality"]["funding_source"] == "WS_ACTIVE_ASSET_CTX"
    assert snapshot["market_quality"]["stale_fields"] == []


def test_foundation_data_snapshot_exposes_oi_funding_without_signal_use(tmp_path) -> None:
    with Store(tmp_path / "hype.db") as store:
        store.insert_open_interest(
            OIPoint(
                "HYPE", 1_000, Decimal("100"), source="HL_WS_ACTIVE_ASSET_CTX", snapshot_json='{"oi":"100"}'
            )
        )
        store.insert_open_interest(
            OIPoint(
                "HYPE", 2_000, Decimal("125"), source="HL_WS_ACTIVE_ASSET_CTX", snapshot_json='{"oi":"125"}'
            )
        )
        store.insert_funding(
            FundingPoint("HYPE", 1_000, Decimal("-0.0001"), source="HL_REST_FUNDING_HISTORY")
        )
        store.insert_funding(FundingPoint("HYPE", 2_000, Decimal("0.0002"), source="HL_WS_ACTIVE_ASSET_CTX"))

        foundation = _foundation_data_snapshot(store, "HYPE", 2_500)

    snapshot = _apply_foundation_data_to_snapshot(_snapshot(), foundation)

    assert snapshot["latest_hype_oi"] == Decimal("125")
    assert snapshot["hype_oi_delta"] == Decimal("25")
    assert snapshot["latest_hype_funding"] == Decimal("0.0002")
    assert snapshot["funding_percentile"] == 100.0
    assert snapshot["funding_acceleration"] == Decimal("0.0003")
    assert snapshot["funding_sign_flip"] is True
    assert snapshot["liquidation_collector_status"]["collection_active"] == "NO"
    assert snapshot["liquidation_collector_status"]["total_events_collected"] == 0
    assert snapshot["liquidation_collector_status"]["collection_health"] == "complete_no_events_collected"
    assert (
        snapshot["liquidation_collector_status"]["readiness_for_future_liquidation_cluster_research"] is False
    )
    assert snapshot["funding"] is None
    assert snapshot["oi_rising"] is False
    assert "liquidation_cluster" not in snapshot
    assert snapshot["foundation_data"]["usage"] == "observation_only_not_signal_input"


def test_liquidation_collector_status_handles_empty_collection(tmp_path) -> None:
    with Store(tmp_path / "hype.db") as store:
        status = _liquidation_collector_status(store, now_ms=2_000)

    assert status["total_events_collected"] == 0
    assert status["latest_event_timestamp_ms"] is None
    assert status["collection_active"] == "NO"
    assert status["collection_health"] == "complete_no_events_collected"
    assert status["days_collected_estimate"] == 0.0
    assert status["readiness_for_future_liquidation_cluster_research"] is False
    assert status["usage"] == "observation_only_not_signal_input"


def test_liquidation_collector_status_handles_active_collection(tmp_path) -> None:
    first = LiquidationEvent(
        timestamp_ms=1_000,
        price=Decimal("10"),
        side="long",
        size=Decimal("2"),
        market="HYPE",
        source="test-source",
    )
    second = LiquidationEvent(
        timestamp_ms=172_801_000,
        price=Decimal("11"),
        side="short",
        size=Decimal("3"),
        market="HYPE",
        source="test-source",
    )

    with Store(tmp_path / "hype.db") as store:
        store.insert_liquidations([first, second])
        foundation = _foundation_data_snapshot(store, "HYPE", 172_802_000)
        status = foundation["liquidation_collector_status"]

    assert status["total_events_collected"] == 2
    assert status["latest_event_timestamp_ms"] == 172_801_000
    assert status["collection_active"] == "YES"
    assert status["collection_health"] == "complete_collecting"
    assert status["days_collected_estimate"] > 1.0
    assert status["readiness_for_future_liquidation_cluster_research"] is True
    assert status["markets"] == ["HYPE"]
    assert status["sources"] == ["test-source"]


def test_liquidation_status_does_not_change_strategy_snapshot_fields(tmp_path) -> None:
    with Store(tmp_path / "hype.db") as store:
        store.insert_liquidation(
            LiquidationEvent(
                timestamp_ms=1_000,
                price=Decimal("10"),
                side="long",
                size=Decimal("2"),
                market="HYPE",
                source="test-source",
            )
        )
        foundation = _foundation_data_snapshot(store, "HYPE", 2_000)

    base = _snapshot()
    snapshot = _apply_foundation_data_to_snapshot(base, foundation)

    assert snapshot["funding"] == base["funding"]
    assert snapshot["oi_rising"] == base["oi_rising"]
    assert "liquidation_cluster" not in snapshot
    assert snapshot["liquidation_collector_status"]["usage"] == "observation_only_not_signal_input"


def test_market_quality_missing_l2_still_blocks_plan(tmp_path) -> None:
    state = MarketQualityState(
        funding=Decimal("0.0001"),
        funding_ts_ms=1_700_000_000_000,
        funding_source="WS_ACTIVE_ASSET_CTX",
    )
    snapshot = _apply_market_quality_to_snapshot(
        _snapshot(),
        state,
        "long",
        _market_quality_cfg(),
        now_ms=1_700_000_000_500,
    )

    summary, payload, trade_count = _run_plan_case(tmp_path, snapshot)

    assert summary.planned_trades == 0
    assert summary.orders_placed == 0
    assert trade_count == 0
    assert payload["reason"] == MARKET_QUALITY_MISSING
    assert "spread_bps" in payload["missing_fields"]
    assert "slippage_est_bps" in payload["missing_fields"]


def test_market_quality_insufficient_depth_does_not_fake_zero_slippage(tmp_path) -> None:
    state = MarketQualityState(
        book=_book(ask_levels=(("101", "1"),), bid_levels=(("99", "1"),)),
        book_source="WS_L2_BOOK",
        funding=Decimal("0.0001"),
        funding_ts_ms=1_700_000_000_000,
        funding_source="WS_ACTIVE_ASSET_CTX",
    )
    snapshot = _apply_market_quality_to_snapshot(
        _snapshot(),
        state,
        "long",
        _market_quality_cfg(),
        now_ms=1_700_000_000_500,
    )

    summary, payload, trade_count = _run_plan_case(tmp_path, snapshot)

    assert snapshot["slippage_est_bps"] is None
    assert "slippage_est_bps" in snapshot["market_quality"]["missing_fields"]
    assert summary.planned_trades == 0
    assert summary.orders_placed == 0
    assert trade_count == 0
    assert payload["reason"] == MARKET_QUALITY_MISSING
    assert "slippage_est_bps" in payload["missing_fields"]


def test_market_quality_stale_data_blocks_plan(tmp_path) -> None:
    state = MarketQualityState(
        book=_book(ts_ms=1_700_000_000_000),
        book_source="WS_L2_BOOK",
        funding=Decimal("0.0001"),
        funding_ts_ms=1_700_000_000_000,
        funding_source="WS_ACTIVE_ASSET_CTX",
    )
    snapshot = _apply_market_quality_to_snapshot(
        _snapshot(),
        state,
        "long",
        _market_quality_cfg(),
        now_ms=1_700_000_120_001,
    )

    summary, payload, trade_count = _run_plan_case(tmp_path, snapshot)

    assert summary.planned_trades == 0
    assert summary.orders_placed == 0
    assert trade_count == 0
    assert payload["reason"] == MARKET_QUALITY_MISSING
    assert "spread_bps" in payload["stale_fields"]
    assert "slippage_est_bps" in payload["stale_fields"]
    assert "spread_bps" in payload["missing_fields"]


def test_market_quality_valid_plumbing_allows_plan_and_no_orders(tmp_path) -> None:
    state = MarketQualityState(
        book=_book(bid_levels=(("99.98", "20"),), ask_levels=(("100.02", "20"),)),
        book_source="WS_L2_BOOK",
        funding=Decimal("0.0001"),
        funding_ts_ms=1_700_000_000_000,
        funding_source="WS_ACTIVE_ASSET_CTX",
    )
    snapshot = _apply_market_quality_to_snapshot(
        _snapshot(),
        state,
        "long",
        _market_quality_cfg(),
        now_ms=1_700_000_000_500,
    )

    summary, payload, trade_count = _run_plan_case(tmp_path, snapshot)

    assert snapshot["spread_bps"] < Decimal("7")
    assert snapshot["slippage_est_bps"] == Decimal("0")
    assert summary.planned_trades == 1
    assert summary.orders_placed == 0
    assert trade_count == 1
    assert payload["final_decision"] == "planned_trade"


def test_rest_warmup_exception_is_logged(monkeypatch, tmp_path, caplog) -> None:
    class FakeClient:
        base_url = "https://example.invalid"

        def __init__(self, *, mode: str) -> None:
            self.mode = mode

    class FailingMarketData:
        def __init__(self, client: FakeClient) -> None:
            self.client = client

        def candles(self, asset: str, interval: str, start_ms: int, end_ms: int) -> list[Candle]:
            raise RuntimeError("rest warmup boom")

    monkeypatch.setattr("src.cli.run_paper.HyperliquidClient", FakeClient)
    monkeypatch.setattr("src.cli.run_paper.MarketData", FailingMarketData)
    summary = PaperRunSummary(started=True)

    with Store(tmp_path / "hype.db") as store, caplog.at_level(logging.WARNING, logger="hype.paper"):
        loaded = _warm_readonly_candles(store, "testnet", summary)

    assert loaded == 0
    assert summary.rest_warmup_ok is False
    assert "Read-only warmup candles unavailable" in caplog.text
    assert "exception_type=RuntimeError" in caplog.text
    assert "exception_message=rest warmup boom" in caplog.text
    assert "endpoint=https://example.invalid" in caplog.text
    assert "asset=HYPE" in caplog.text
    assert "timeframe=5m" in caplog.text
    assert "channel=REST:candles_snapshot" in caplog.text


def test_rest_fallback_persists_candles_and_marks_source(monkeypatch, tmp_path) -> None:
    calls: list[str] = []

    def fake_evaluate(store: Store, summary: PaperRunSummary, *, source: str) -> None:
        calls.append(source)

    monkeypatch.setattr("src.cli.run_paper._evaluate_latest_candle", fake_evaluate)
    candles = [
        Candle("HYPE", "5m", 0, Decimal("10"), Decimal("11"), Decimal("9"), Decimal("10.5"), Decimal("100")),
        Candle(
            "HYPE",
            "5m",
            300_000,
            Decimal("10.5"),
            Decimal("12"),
            Decimal("10"),
            Decimal("11"),
            Decimal("120"),
        ),
        Candle(
            "HYPE",
            "5m",
            600_000,
            Decimal("11"),
            Decimal("13"),
            Decimal("10.8"),
            Decimal("12"),
            Decimal("150"),
        ),
    ]
    summary = PaperRunSummary(started=True, duration_seconds=60 * 60)

    with Store(tmp_path / "hype.db") as store:
        result = _record_rest_fallback_candles(store, summary, candles, None, now_ms=900_000)
        persisted = store.query_candles("HYPE", "5m", 0, 900_000)

    assert result.returned == 3
    assert result.valid == 3
    assert result.inserted == 3
    assert result.evaluated == 1
    assert calls == ["REST_FALLBACK"]
    assert len(persisted) == 3
    assert summary.candle_events == 1
    assert summary.source_counts["REST_FALLBACK"] == 1
    assert summary.source_counts["REST_FALLBACK_EVALUATED"] == 1


def test_empty_rest_fallback_response_does_not_crash(tmp_path) -> None:
    summary = PaperRunSummary(started=True, duration_seconds=60 * 60)

    with Store(tmp_path / "hype.db") as store:
        result = _record_rest_fallback_candles(store, summary, [], None, now_ms=900_000)

    assert result.returned == 0
    assert result.valid == 0
    assert result.inserted == 0
    assert result.evaluated == 0
    assert summary.candle_events == 0
    assert summary.source_counts == {}


def test_malformed_rest_fallback_response_does_not_crash(tmp_path, caplog) -> None:
    summary = PaperRunSummary(started=True, duration_seconds=60 * 60)
    malformed = [
        {"asset": "HYPE", "interval": "5m"},
        SimpleNamespace(asset="BTC", interval="5m", open_ts_ms=0, o=1, h=1, l=1, c=1, v=1),
        SimpleNamespace(asset="HYPE", interval="5m", open_ts_ms="bad", o=1, h=1, l=1, c=1, v=1),
    ]

    with Store(tmp_path / "hype.db") as store, caplog.at_level(logging.WARNING, logger="hype.paper"):
        result = _record_rest_fallback_candles(
            store,
            summary,
            malformed,
            None,
            now_ms=900_000,
            endpoint="https://api.hyperliquid.xyz",
            asset="HYPE",
            timeframe="5m",
        )
        persisted = store.query_candles("HYPE", "5m", 0, 900_000)

    assert result.returned == 3
    assert result.valid == 0
    assert result.inserted == 0
    assert result.evaluated == 0
    assert persisted == []
    assert "REST candle fallback skipped malformed candle" in caplog.text
    assert "endpoint=https://api.hyperliquid.xyz" in caplog.text
    assert "asset=HYPE" in caplog.text
    assert "timeframe=5m" in caplog.text
    assert "exception_type=ValueError" in caplog.text


def test_rest_warmup_empty_response_is_warning_not_indexerror(monkeypatch, tmp_path, caplog) -> None:
    class FakeClient:
        base_url = "https://example.invalid"

        def __init__(self, *, mode: str) -> None:
            self.mode = mode

    class EmptyMarketData:
        def __init__(self, client: FakeClient) -> None:
            self.client = client

        def candles(self, asset: str, interval: str, start_ms: int, end_ms: int) -> list[Candle]:
            return []

    monkeypatch.setattr("src.cli.run_paper.HyperliquidClient", FakeClient)
    monkeypatch.setattr("src.cli.run_paper.MarketData", EmptyMarketData)
    summary = PaperRunSummary(started=True, duration_seconds=60 * 60)

    with Store(tmp_path / "hype.db") as store, caplog.at_level(logging.WARNING, logger="hype.paper"):
        loaded = _warm_readonly_candles(store, "testnet", summary)

    assert loaded == 0
    assert summary.rest_warmup_ok is False
    assert "Read-only warmup candles unavailable" in caplog.text
    assert "no valid warmup candles returned=0" in caplog.text
    assert "IndexError" not in caplog.text


def test_rest_warmup_malformed_response_is_warning_not_indexerror(monkeypatch, tmp_path, caplog) -> None:
    class FakeClient:
        base_url = "https://example.invalid"

        def __init__(self, *, mode: str) -> None:
            self.mode = mode

    class MalformedMarketData:
        def __init__(self, client: FakeClient) -> None:
            self.client = client

        def candles(self, asset: str, interval: str, start_ms: int, end_ms: int) -> list[object]:
            return [
                {"s": "HYPE"},
                SimpleNamespace(asset="BTC", interval="5m", open_ts_ms=0, o=1, h=1, l=1, c=1, v=1),
            ]

    monkeypatch.setattr("src.cli.run_paper.HyperliquidClient", FakeClient)
    monkeypatch.setattr("src.cli.run_paper.MarketData", MalformedMarketData)
    summary = PaperRunSummary(started=True, duration_seconds=60 * 60)

    with Store(tmp_path / "hype.db") as store, caplog.at_level(logging.WARNING, logger="hype.paper"):
        loaded = _warm_readonly_candles(store, "testnet", summary)

    assert loaded == 0
    assert summary.rest_warmup_ok is False
    assert "REST warmup skipped malformed candle" in caplog.text
    assert "endpoint=https://example.invalid" in caplog.text
    assert "asset=HYPE" in caplog.text
    assert "timeframe=5m" in caplog.text
    assert "IndexError" not in caplog.text


def test_summary_dict_includes_feed_health_fields() -> None:
    summary = PaperRunSummary(started=True, duration_seconds=60)
    summary.feed_health = "healthy"
    summary.last_market_event_at = 1
    summary.last_candle_event_at = 2
    summary.last_reconnect_error = "mock"
    summary.reconnects = 3
    summary.ws_subscribed_confirmed = True
    summary.rest_warmup_ok = True
    summary.source_counts = {"REST_FALLBACK": 1}
    summary.liquidation_collector_status = {
        "total_events_collected": 1,
        "latest_event_timestamp_ms": 2,
        "collection_active": "YES",
        "collection_health": "complete_collecting",
        "days_collected_estimate": 0.0,
        "readiness_for_future_liquidation_cluster_research": True,
    }

    payload = _summary_dict(summary)

    assert payload["feed_health"] == "healthy"
    assert payload["last_market_event_at"] == 1
    assert payload["last_candle_event_at"] == 2
    assert payload["last_reconnect_error"] == "mock"
    assert payload["reconnect_count"] == 3
    assert payload["ws_subscribed_confirmed"] is True
    assert payload["rest_warmup_ok"] is True
    assert payload["source_counts"] == {"REST_FALLBACK": 1}
    assert payload["liquidation_collector_status"]["collection_active"] == "YES"
    assert (
        payload["diagnostics"]["liquidation_collector_status"]["collection_health"] == "complete_collecting"
    )


def test_paper_signal_evaluation_persists_confidence_telemetry(tmp_path) -> None:
    long_decision = _decision(
        fire=False,
        side=None,
        confidence=0.0,
        invalidation="trend_filter_failed",
        reason_codes=("regime:bull", "squeeze_release_up", "blocked:trend_filter_failed"),
        rules_passed=("regime_allowed", "squeeze_release_up"),
        rules_failed=("trend_filter",),
    )
    short_decision = _decision(
        fire=True,
        side="short",
        confidence=87.5,
        reason_codes=("regime:bear", "confirmation_15m_short", "volume_confirmation"),
        rules_passed=(
            "regime_allowed",
            "downside_breakdown",
            "trend_filter",
            "bearish_structure",
            "confirmation_15m",
            "volume_confirmation",
        ),
    )
    snapshot = _snapshot()

    payload = build_signal_evaluation_payload("BEAR", long_decision, short_decision, snapshot, snapshot)

    with Store(tmp_path / "hype.db") as store:
        store.insert_journal(
            "paper_decision",
            "signal_evaluated",
            json.dumps(payload, default=str),
            boot_id="paper",
            ts_ms=1_000,
        )
        row = store.conn.execute(
            "SELECT snapshot_json FROM journal WHERE reason = ?", ("signal_evaluated",)
        ).fetchone()

    persisted = json.loads(row["snapshot_json"])
    assert persisted["event_schema"] == "paper_signal_confidence_v1"
    assert persisted["confidence_score"] == 87.5
    assert persisted["candidate_confidence_score"] == 87.5
    assert persisted["final_confidence_score"] == 87.5
    assert persisted["signals"]["short"]["final_decision"] == "valid_signal"
    assert persisted["signals"]["short"]["candidate_confidence_score"] == 87.5
    assert persisted["signals"]["short"]["final_confidence_score"] == 87.5
    assert persisted["signals"]["long"]["candidate_confidence_score"] > 0
    assert persisted["signals"]["long"]["final_confidence_score"] == 0.0
    assert persisted["signals"]["long"]["final_decision"] == "rejected"
    assert persisted["signals"]["short"]["confidence_components"]["confirmation_15m"]["pass"] is True
    assert persisted["signals"]["long"]["confidence_components"]["trend_alignment"]["pass"] is False
    assert "blocked:trend_filter_failed" in persisted["signals"]["long"]["rejection_reason_codes"]
    assert persisted["confidence_components"]["confirmation_15m"]["pass"] is True
    assert persisted["timeframe_stack"] == {
        "execution": "5m",
        "confirmation": "15m",
        "trend": "1h",
        "regime": "4h",
    }
    assert persisted["timeframe_stack_snapshot"]["confirmation_15m"]["close"] == "58.0"


def test_confidence_statistics_report_reads_signal_and_planned_trade_telemetry() -> None:
    short_decision = _decision(
        fire=True,
        side="short",
        confidence=81.0,
        reason_codes=("regime:bear", "confirmation_15m_short"),
        rules_passed=("regime_allowed", "trend_filter", "bearish_structure", "confirmation_15m"),
    )
    long_decision = _decision(
        fire=False,
        side=None,
        confidence=0.0,
        invalidation="trend_filter_failed",
        reason_codes=("regime:bull", "squeeze_release_up", "blocked:trend_filter_failed"),
        rules_passed=("regime_allowed", "squeeze_release_up"),
        rules_failed=("trend_filter",),
    )
    snapshot = _snapshot()
    signal_payload = build_signal_evaluation_payload(
        "BEAR", long_decision, short_decision, snapshot, snapshot
    )
    plan_payload = build_execution_plan_payload(
        SimpleNamespace(
            asset="HYPE",
            side="short",
            proposed_size=Decimal("1.5"),
            entry_type="market",
            stop_loss=SimpleNamespace(trigger_price=Decimal("59")),
            take_profit_plan=(object(), object()),
            signal_snapshot=json.dumps(snapshot, default=str),
        ),
        short_decision,
    )

    stats = confidence_statistics_from_payloads([signal_payload, plan_payload])
    report = signal_statistics_report_markdown([signal_payload, plan_payload])
    rejected_candidate = signal_payload["signals"]["long"]["candidate_confidence_score"]

    assert rejected_candidate > 0
    assert signal_payload["signals"]["long"]["final_confidence_score"] == 0.0
    assert plan_payload["candidate_confidence_score"] == 81.0
    assert plan_payload["final_confidence_score"] == 81.0
    assert stats["candidate"]["average"] == pytest.approx((rejected_candidate + 81.0) / 2)
    assert stats["final"]["average"] == pytest.approx((0.0 + 81.0) / 2)
    assert stats["average"] == stats["candidate"]["average"]
    assert stats["candidate"]["by_side"]["short"]["average"] == pytest.approx(81.0)
    assert stats["final"]["by_side"]["long"]["average"] == 0.0
    assert stats["near_miss"]["scores"] == [rejected_candidate]
    assert stats["planned_trade_scores"] == [81.0]
    assert "Average candidate confidence" in report
    assert "Average final confidence" in report
    assert "Near-miss candidate confidence" in report
    assert "Confidence of planned trades: [81.0]" in report


def _run_plan_case(
    tmp_path,
    snapshot: dict[str, object],
    *,
    side: str = "long",
    regime: str = "BULL",
    asset: str = "HYPE",
    extra: dict[str, object] | None = None,
) -> tuple[PaperRunSummary, dict[str, object], int]:
    cfg = _market_quality_cfg()
    summary = PaperRunSummary(started=True, duration_seconds=60)
    signal = _decision(
        fire=True,
        side=side,
        confidence=100.0,
        reason_codes=(f"regime:{regime.lower()}",),
        rules_passed=("regime_allowed",),
        snapshot=snapshot,
        asset=asset,
        extra=extra,
    )

    with Store(tmp_path / "hype.db") as store:
        _plan_trade(store, summary, signal, side, regime, _features(), 0, cfg)
        row = store.conn.execute(
            "SELECT reason, snapshot_json FROM journal WHERE event = ? ORDER BY journal_id DESC LIMIT 1",
            ("paper_decision",),
        ).fetchone()
        trade_count = int(store.conn.execute("SELECT COUNT(*) AS count FROM trades").fetchone()["count"])

    assert row is not None
    return summary, json.loads(row["snapshot_json"]), trade_count


def _market_quality_cfg() -> dict[str, object]:
    return {
        "filters": {
            "spread_bps_max": 7,
            "funding_long_max": 0.0007,
            "funding_short_min": 0.0,
        },
        "execution": {"max_slippage_bps": 20},
    }


def _market_quality_snapshot(**updates: object) -> dict[str, object]:
    snapshot = _snapshot()
    snapshot.update(
        {
            "spread_bps": "2",
            "slippage_est_bps": "5",
            "funding": "0.0001",
        }
    )
    snapshot.update({key: value for key, value in updates.items() if key != "x_signal_active"})
    return snapshot


def _book(
    *,
    ts_ms: int = 1_700_000_000_000,
    bid_levels: tuple[tuple[str, str], ...] = (("99", "10"), ("98", "10")),
    ask_levels: tuple[tuple[str, str], ...] = (("101", "9"), ("102", "10")),
) -> BookSnapshot:
    return BookSnapshot(
        asset="HYPE",
        ts_ms=ts_ms,
        bids=[BookLevel(Decimal(price), Decimal(size)) for price, size in bid_levels],
        asks=[BookLevel(Decimal(price), Decimal(size)) for price, size in ask_levels],
    )


def _features() -> dict[str, list[Decimal] | list[int]]:
    return {
        "ts_ms": [1_700_000_000_000],
        "close": [Decimal("58")],
        "atr": [Decimal("0.5")],
    }


def _decision(
    *,
    fire: bool,
    side: str | None,
    confidence: float,
    invalidation: str | None = None,
    reason_codes: tuple[str, ...] = (),
    rules_passed: tuple[str, ...] = (),
    rules_failed: tuple[str, ...] = (),
    snapshot: dict[str, object] | None = None,
    asset: str = "HYPE",
    extra: dict[str, object] | None = None,
) -> SignalDecision:
    resolved_snapshot = _snapshot() if snapshot is None else snapshot
    return SignalDecision(
        fire=fire,
        asset=asset,
        side=side,
        timestamp=1_000,
        regime="BEAR",
        confidence_score=confidence,
        reason_codes=reason_codes,
        invalidation_reason=invalidation,
        proposed_stop_atr_mult=0.9,
        proposed_tp_plan=(TPLevel(r=0.6, fraction=0.7),),
        snapshot_json=json.dumps(resolved_snapshot, default=str),
        rules_passed=rules_passed,
        rules_failed=rules_failed,
        extra=extra,
    )


def _snapshot() -> dict[str, object]:
    return {
        "asset": "HYPE",
        "timeframe_stack": {"execution": "5m", "confirmation": "15m", "trend": "1h", "regime": "4h"},
        "execution_5m": {"close": "58.0", "volume": "1000", "atr": "0.4"},
        "confirmation_15m": {"close": "58.0", "ema20": "59.0", "aligned_down": True, "rel_volume": "2.5"},
        "trend_1h": {"close": "58.2", "ema20": "60.0", "ema50": "60.5"},
        "regime_4h": {"close": "58.4", "ema20": "60.2"},
        "price": "58.0",
        "h1_ema20": "60.0",
        "h1_ema50": "60.5",
        "rel_volume": "2.5",
        "bearish_structure": True,
        "oi_rising": False,
        "funding": None,
    }
