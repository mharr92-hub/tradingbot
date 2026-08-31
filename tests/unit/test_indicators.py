"""Unit tests for Phase 1B indicator helpers."""
from __future__ import annotations

from decimal import Decimal

import pytest

from src.indicators.atr import ATR, atr
from src.indicators.ema import EMA, ema
from src.indicators.regime import Regime, RegimeInputs, classify, composite_score
from src.indicators.squeeze import bb_width_percentile, squeeze_state
from src.indicators.structure import Pivot, classify_structure, find_pivots
from src.indicators.volume import rel_volume, volume_ma


def dec(value: str) -> Decimal:
    return Decimal(value)


def test_atr_calculation() -> None:
    highs = [dec("10"), dec("12"), dec("14"), dec("13")]
    lows = [dec("9"), dec("10"), dec("13"), dec("12")]
    closes = [dec("9.5"), dec("11"), dec("13.5"), dec("12.5")]

    values = atr(highs, lows, closes, period=3)

    assert values[0] == Decimal("0")
    assert values[1] == Decimal("0")
    assert float(values[2]) == pytest.approx(2.1666666667)
    assert float(values[3]) == pytest.approx(1.9444444444)


def test_atr_streaming_and_insufficient_data() -> None:
    indicator = ATR(period=3)

    assert indicator.value == Decimal("0")
    assert indicator.update(dec("10"), dec("9"), dec("9.5")) == Decimal("0")
    assert indicator.update(dec("12"), dec("10"), dec("11")) == Decimal("0")
    assert float(indicator.update(dec("14"), dec("13"), dec("13.5"))) == pytest.approx(2.1666666667)
    assert atr([dec("1")], [dec("0.5")], [dec("0.8")], period=14) == [Decimal("0")]


def test_ema_calculation_and_short_series() -> None:
    values = [dec("10"), dec("12"), dec("14")]

    result = ema(values, period=3)

    assert result == [dec("10"), dec("11.0"), dec("12.50")]
    assert ema([], period=20) == []

    streaming = EMA(period=3)
    assert streaming.value == Decimal("0")
    assert streaming.update(dec("10")) == dec("10")
    assert streaming.update(dec("12")) == dec("11.0")


def test_relative_volume_and_zero_volume_safety() -> None:
    volumes = [dec("10"), dec("20"), dec("30"), dec("40")]

    assert volume_ma(volumes, period=2) == [dec("10"), dec("15"), dec("25"), dec("35")]
    assert rel_volume(volumes, lookback=3) == dec("2")
    assert rel_volume([dec("0"), dec("10")], lookback=1) == Decimal("0")
    assert rel_volume([], lookback=50) == Decimal("0")


def test_squeeze_active_and_release() -> None:
    active_closes = [dec("10") for _ in range(24)]
    active_highs = [dec("11") for _ in range(24)]
    active_lows = [dec("9") for _ in range(24)]

    active = squeeze_state(
        active_closes,
        active_highs,
        active_lows,
        bb_period=5,
        kc_period=5,
        min_release_bars=3,
    )

    assert active.in_squeeze
    assert active.squeeze_bars >= 3

    release = squeeze_state(
        active_closes + [dec("20")],
        active_highs + [dec("20")],
        active_lows + [dec("20")],
        bb_period=5,
        kc_period=5,
        min_release_bars=3,
    )

    assert release.just_released
    assert release.released_direction == "up"
    assert release.bb_width > Decimal("0")
    assert Decimal("0") <= bb_width_percentile(active_closes + [dec("20")], period=5) <= Decimal("1")


def test_squeeze_insufficient_data() -> None:
    snap = squeeze_state([dec("10")], [dec("11")], [dec("9")])

    assert not snap.in_squeeze
    assert not snap.just_released
    assert snap.bb_width == Decimal("0")


def test_pivot_detection_and_structure_labels() -> None:
    highs = [dec("1"), dec("2"), dec("5"), dec("2"), dec("3"), dec("6"), dec("3"), dec("2"), dec("4"), dec("3"), dec("7"), dec("3")]
    lows = [dec("1"), dec("1.5"), dec("2"), dec("1"), dec("2"), dec("3"), dec("2.5"), dec("0.8"), dec("2"), dec("1.5"), dec("3"), dec("2")]

    pivots = find_pivots(highs, lows, left=1, right=1)
    kinds = [pivot.kind for pivot in pivots]
    snapshot = classify_structure(pivots)

    assert "HH" in kinds
    assert "HL" in kinds
    assert "LH" in kinds
    assert "LL" in kinds
    assert snapshot.is_bullish_structure
    assert not snapshot.is_bearish_structure
    assert snapshot.last_swing_high == dec("7")
    assert snapshot.last_swing_low == dec("1.5")


def test_manual_bearish_structure_labels() -> None:
    pivots = [
        Pivot(ts_ms=1, price=dec("10"), kind="HH"),
        Pivot(ts_ms=2, price=dec("8"), kind="HL"),
        Pivot(ts_ms=3, price=dec("9"), kind="LH"),
        Pivot(ts_ms=4, price=dec("7"), kind="LL"),
    ]

    snapshot = classify_structure(pivots)

    assert snapshot.is_bearish_structure
    assert not snapshot.is_bullish_structure


def test_composite_regime_scoring() -> None:
    score = composite_score(structure=80, btc_alignment=70, vol_expansion=60, buyback=50)
    breakdown = classify(
        RegimeInputs(
            structure_score=90,
            btc_trend_up=True,
            eth_trend_up=True,
            btc_momentum_24h=0.05,
            eth_momentum_24h=0.02,
            volatility_relative=2.0,
            squeeze_released=True,
            bb_width_percentile=0.1,
            buyback_strength=0.7,
        )
    )

    assert score == pytest.approx(70.0)
    assert breakdown.composite >= 75
    assert breakdown.regime == Regime.STRONG_BULL


def test_regime_risk_off_override() -> None:
    breakdown = classify(
        {
            "structure_score": 95,
            "btc_trend_up": True,
            "eth_trend_up": True,
            "volatility_relative": 2.0,
            "squeeze_released": True,
            "buyback_strength": 1.0,
            "risk_off": True,
        }
    )

    assert breakdown.regime == Regime.RISK_OFF
    assert breakdown.composite > 0


def test_regime_insufficient_neutral_inputs() -> None:
    breakdown = classify({})

    assert breakdown.regime in {Regime.CHOP, Regime.BEAR}
    assert 0 <= breakdown.composite <= 100
