"""Unit tests for pure signal generation."""
from __future__ import annotations

import inspect
import json

from src.indicators.regime import Regime
from src.signals.long_signal import LongSignal
from src.signals.short_signal import ShortSignal


CFG = {
    "filters": {
        "rel_vol_long": 1.15,
        "rel_vol_short": 1.75,
        "funding_long_max": 0.0007,
        "funding_short_min": 0.0,
        "spread_bps_max": 7,
        "max_pct_above_h1_ema20": 0.10,
        "max_pct_above_h1_ema50": 0.18,
        "parabolic_max_5m_run_pct": 0.08,
    },
    "stops": {
        "long_sl_atr_mult": 1.1,
        "short_sl_atr_mult": 0.9,
        "long_tp": [{"R": 0.8, "frac": 0.5}, {"R": 1.5, "frac": 0.35}],
        "short_tp": [{"R": 0.6, "frac": 0.7}, {"R": 1.2, "frac": 0.3}],
    },
    "execution": {"max_slippage_bps": 20},
}


def long_snap(**overrides):
    snap = {
        "asset": "HYPE",
        "timestamp": 1_700_000_000_000,
        "price": 105,
        "h1_ema20": 100,
        "h1_ema50": 95,
        "squeeze_released_up": True,
        "rel_volume": 1.5,
        "oi_rising": True,
        "funding": 0.0001,
        "spread_bps": 2,
        "slippage_est_bps": 5,
        "run_pct_5m": 0.02,
        "confirmation_15m": {
            "close": 104,
            "ema20": 100,
            "aligned_up": True,
            "rejecting_breakout": False,
            "rel_volume": 1.2,
        },
    }
    snap.update(overrides)
    return snap


def short_snap(**overrides):
    snap = {
        "asset": "HYPE",
        "timestamp": 1_700_000_000_000,
        "price": 90,
        "h1_ema50": 100,
        "breakdown_5m": True,
        "bearish_structure": True,
        "btc_eth_weak": True,
        "rel_volume": 2.0,
        "funding": 0.0001,
        "spread_bps": 2,
        "slippage_est_bps": 5,
        "confirmation_15m": {
            "close": 94,
            "ema20": 96,
            "aligned_down": True,
            "confirms_breakdown": True,
            "rel_volume": 2.0,
        },
    }
    snap.update(overrides)
    return snap


def test_valid_bull_long() -> None:
    decision = LongSignal(CFG).check(long_snap(), Regime.BULL)

    assert decision.fire
    assert decision.side == "long"
    assert decision.regime == "BULL"
    assert decision.confidence_score > 0
    assert decision.proposed_stop_atr_mult == 1.1
    assert decision.proposed_tp_plan[0].r == 0.8


def test_parabolic_long_blocked() -> None:
    decision = LongSignal(CFG).check(long_snap(price=113, h1_ema20=100), Regime.STRONG_BULL)

    assert not decision.fire
    assert decision.invalidation_reason == "anti_parabolic_block"
    assert "blocked:anti_parabolic_block" in decision.reason_codes


def test_macro_risk_marks_size_reduction() -> None:
    decision = LongSignal(CFG).check(long_snap(macro_risk=True), Regime.BULL)

    assert decision.fire
    assert decision.size_reduction_required
    assert "macro_size_reduction_required" in decision.reason_codes


def test_long_requires_15m_confirmation() -> None:
    decision = LongSignal(CFG).check(
        long_snap(confirmation_15m={"close": 99, "ema20": 100, "rejecting_breakout": True, "rel_volume": 1.2}),
        Regime.BULL,
    )

    assert not decision.fire
    assert decision.invalidation_reason == "confirmation_15m_failed"


def test_valid_bear_short() -> None:
    decision = ShortSignal(CFG).check(short_snap(), Regime.BEAR)

    assert decision.fire
    assert decision.side == "short"
    assert decision.proposed_stop_atr_mult == 0.9
    assert decision.proposed_tp_plan[0].r == 0.6
    assert "no_hero_holding" in decision.reason_codes


def test_short_requires_15m_confirmation() -> None:
    decision = ShortSignal(CFG).check(
        short_snap(confirmation_15m={"close": 98, "ema20": 96, "aligned_down": False, "rel_volume": 2.0}),
        Regime.BEAR,
    )

    assert not decision.fire
    assert decision.invalidation_reason == "confirmation_15m_failed"


def test_valid_risk_off_crash_short() -> None:
    decision = ShortSignal(CFG).check(
        short_snap(liquidation_cluster=True, fast_breakdown=True, rel_volume=3.0),
        Regime.RISK_OFF,
    )

    assert decision.fire
    assert decision.crash_short
    assert "crash_short" in decision.reason_codes


def test_short_blocked_in_bull_regime() -> None:
    decision = ShortSignal(CFG).check(short_snap(), Regime.BULL)

    assert not decision.fire
    assert decision.invalidation_reason == "regime_not_short_allowed"


def test_long_blocked_in_risk_off() -> None:
    decision = LongSignal(CFG).check(long_snap(), Regime.RISK_OFF)

    assert not decision.fire
    assert decision.invalidation_reason == "regime:risk_off"


def test_strict_chop_behavior() -> None:
    blocked = LongSignal(CFG).check(long_snap(oi_rising=None), Regime.CHOP)
    allowed = LongSignal(CFG).check(long_snap(strict_chop_ok=True), Regime.CHOP)

    assert not blocked.fire
    assert blocked.invalidation_reason == "strict_chop_required"
    assert allowed.fire
    assert "regime:chop_strict" in allowed.reason_codes


def test_reason_codes_and_snapshot_json_included() -> None:
    decision = LongSignal(CFG).check(long_snap(), Regime.BULL)
    payload = json.loads(decision.snapshot_json)

    assert decision.reason_codes
    assert "squeeze_release_up" in decision.reason_codes
    assert payload["asset"] == "HYPE"
    assert payload["timestamp"] == 1_700_000_000_000


def test_no_order_placement_exists() -> None:
    long_source = inspect.getsource(LongSignal)
    short_source = inspect.getsource(ShortSignal)

    assert "place_order" not in long_source + short_source
    assert "place_market" not in long_source + short_source
    assert "exchange" not in long_source.lower() + short_source.lower()
