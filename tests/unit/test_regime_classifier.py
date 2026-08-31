"""Unit tests for the dedicated regime classifier."""
from __future__ import annotations

import json

from src.indicators.regime import Regime, RegimeClassifier, RegimeSnapshot, classify


def test_strong_bull_classification() -> None:
    result = classify(
        RegimeSnapshot(
            ts_ms=1,
            structure_score=90,
            btc_trend_up=True,
            eth_trend_up=True,
            btc_momentum_24h=0.04,
            eth_momentum_24h=0.02,
            volatility_relative=1.8,
            squeeze_released=True,
            bb_width_percentile=0.10,
            buyback_strength=0.60,
        )
    )

    assert result.regime == Regime.STRONG_BULL
    assert result.composite >= 75


def test_bull_classification() -> None:
    result = classify(
        RegimeSnapshot(
            ts_ms=1,
            structure_score=70,
            btc_trend_up=True,
            eth_trend_up=False,
            btc_momentum_24h=0.01,
            volatility_relative=1.4,
            bb_width_percentile=0.40,
            buyback_strength=0.30,
        )
    )

    assert result.regime == Regime.BULL
    assert 55 <= result.composite < 75


def test_chop_classification() -> None:
    result = classify(
        RegimeSnapshot(
            ts_ms=1,
            structure_score=50,
            btc_trend_up=False,
            eth_trend_up=False,
            volatility_relative=1.0,
            bb_width_percentile=0.50,
            buyback_strength=0.0,
        )
    )

    assert result.regime == Regime.CHOP
    assert 35 <= result.composite < 55


def test_bear_classification() -> None:
    result = classify(
        RegimeSnapshot(
            ts_ms=1,
            structure_score=10,
            btc_trend_up=False,
            eth_trend_up=False,
            btc_momentum_24h=-0.05,
            eth_momentum_24h=-0.03,
            volatility_relative=0.7,
            bb_width_percentile=0.90,
            buyback_strength=0.0,
        )
    )

    assert result.regime == Regime.BEAR
    assert result.composite < 35


def test_risk_off_override_from_btc_drawdown() -> None:
    result = classify(
        RegimeSnapshot(
            ts_ms=1,
            structure_score=95,
            btc_trend_up=True,
            eth_trend_up=True,
            volatility_relative=2.0,
            squeeze_released=True,
            buyback_strength=1.0,
            btc_drawdown_24h=-0.05,
        )
    )

    assert result.regime == Regime.RISK_OFF
    assert "risk_off:btc_drawdown_24h" in result.reason_codes


def test_risk_off_override_from_liquidation_cluster() -> None:
    result = classify(
        RegimeSnapshot(
            ts_ms=1,
            structure_score=95,
            btc_trend_up=True,
            eth_trend_up=True,
            volatility_relative=2.0,
            hype_liq_cluster_usd_1h=10_000_000,
        )
    )

    assert result.regime == Regime.RISK_OFF
    assert "risk_off:hype_liq_cluster_usd_1h" in result.reason_codes


def test_parabolic_classification() -> None:
    result = classify(
        RegimeSnapshot(
            ts_ms=1,
            structure_score=95,
            btc_trend_up=True,
            eth_trend_up=True,
            btc_momentum_24h=0.05,
            eth_momentum_24h=0.02,
            volatility_relative=2.2,
            realized_vol_percentile_5m=0.91,
            squeeze_released=True,
            bb_width_percentile=0.05,
            buyback_strength=0.80,
            price=113.0,
            h1_ema20=100.0,
            volume_relative=2.1,
            oi_rising=True,
            price_rising=True,
        )
    )

    assert result.regime == Regime.PARABOLIC
    assert "price_gt_12pct_above_h1_ema20" in result.reason_codes
    assert "oi_rising_with_price" in result.reason_codes


def test_reason_codes_and_snapshot_json_included() -> None:
    result = RegimeClassifier().classify(RegimeSnapshot(ts_ms=123, structure_score=60, asset="HYPE"))
    payload = json.loads(result.snapshot_json)

    assert result.reason_codes
    assert any(code.startswith("structure:") for code in result.reason_codes)
    assert payload["ts_ms"] == 123
    assert payload["asset"] == "HYPE"
