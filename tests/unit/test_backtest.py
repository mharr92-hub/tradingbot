"""Unit tests for offline backtest support."""
from __future__ import annotations

from decimal import Decimal

import pytest

from src.backtest.costs import CostsConfig, dynamic_size_from_atr, net_pnl_after_costs, slippage_model
from src.backtest.engine import Backtest, BacktestDataError, BacktestTrade, compute_metrics
from src.backtest.vbt_signals import build_features, classify_series, long_signal_series, signal_snapshot
from src.exchange.market_data import Candle


def candles(count: int = 90) -> list[Candle]:
    rows: list[Candle] = []
    price = Decimal("100")
    for index in range(count):
        if index > 24:
            price += Decimal("0.04")
        if index in (36, 60):
            price += Decimal("0.9")
        volume = Decimal("1000") if index < 30 else Decimal("2400")
        rows.append(
            Candle(
                asset="HYPE",
                interval="5m",
                open_ts_ms=1_700_000_000_000 + index * 5 * 60 * 1000,
                o=price - Decimal("0.05"),
                h=price + Decimal("0.12"),
                l=price - Decimal("0.12"),
                c=price,
                v=volume,
            )
        )
    return rows


def test_cost_model_includes_fee_spread_slippage_and_funding() -> None:
    costs = CostsConfig(taker_fee_bps=4, base_slippage_bps=3, spread_bps=2)

    net, breakdown = net_pnl_after_costs(
        side="long",
        entry_price=Decimal("100"),
        exit_price=Decimal("102"),
        size=Decimal("2"),
        costs=costs,
        holding_hours=8,
        funding_rate=Decimal("0.0001"),
    )

    assert breakdown.fees > 0
    assert breakdown.spread > 0
    assert breakdown.slippage > 0
    assert breakdown.funding > 0
    assert net < Decimal("4")
    assert slippage_model({"size": Decimal("1000"), "top5_depth_usd": Decimal("1000")}, costs) >= 3


def test_features_support_locked_timeframe_stack() -> None:
    features = build_features(candles(), {"indicators": {"atr_period": 14}})

    assert features["timeframe_stack"] == {
        "execution": "5m",
        "confirmation": "15m",
        "trend": "1h",
        "regime": "4h",
    }
    assert len(features["confirmation_15m"]["ema20"]) == len(features["close"])
    assert len(features["trend_1h"]["ema50"]) == len(features["close"])
    assert len(features["regime_4h"]["close"]) == len(features["close"])


def test_signal_series_uses_existing_signal_model() -> None:
    cfg = {"filters": {"rel_vol_long": 1.1, "max_pct_above_h1_ema20": 0.2}, "stops": {"long_sl_atr_mult": 1.1}}
    features = build_features(candles(120), cfg)
    regimes = classify_series(features, cfg)
    entries, exits = long_signal_series(features, regimes, cfg)

    assert len(entries) == len(features["close"])
    assert len(exits) == len(features["close"])
    assert any(entries)


def test_signal_snapshot_includes_all_timeframe_layers() -> None:
    features = build_features(candles(120), {"indicators": {"atr_period": 14}})
    snap = signal_snapshot(features, 60, side="long")

    assert snap["timeframe_stack"] == {
        "execution": "5m",
        "confirmation": "15m",
        "trend": "1h",
        "regime": "4h",
    }
    assert "execution_5m" in snap
    assert "confirmation_15m" in snap
    assert "trend_1h" in snap
    assert "regime_4h" in snap


def test_dynamic_size_from_atr_returns_safe_series() -> None:
    sizes = dynamic_size_from_atr(
        {"close": [Decimal("100")], "atr": [Decimal("2")], "side": ["long"]},
        ["BULL"],
        {"equity": 1000, "atr_stop_mult": 1.1},
    )

    assert sizes[0] > 0


def test_compute_metrics_handles_wins_losses_and_empty() -> None:
    trades = [
        BacktestTrade("HYPE", "long", "BULL", 1, 2, Decimal("100"), Decimal("101"), Decimal("1"), Decimal("5"), Decimal("1"), 1.0, "tp"),
        BacktestTrade("HYPE", "short", "BEAR", 3, 4, Decimal("100"), Decimal("101"), Decimal("1"), Decimal("-2"), Decimal("1"), -1.0, "sl"),
    ]

    metrics = compute_metrics(trades)
    empty = compute_metrics([])

    assert metrics["profit_factor"] == 2.5
    assert metrics["win_rate"] == 0.5
    assert metrics["trade_count"] == 2
    assert empty["trade_count"] == 0
    assert empty["profit_factor"] == 0.0


def test_missing_db_fails_safely(tmp_path) -> None:
    with pytest.raises(BacktestDataError, match="database file does not exist"):
        Backtest().run(tmp_path / "missing.db", 1, 2, CostsConfig())
