"""Integration tests for signal decisions flowing into risk gates."""
from __future__ import annotations

from decimal import Decimal

from src.indicators.regime import Regime
from src.risk.caps import RiskCaps, TodayStats
from src.risk.sizing import atr_position_size
from src.signals.long_signal import LongSignal


CFG = {
    "filters": {
        "rel_vol_long": 1.15,
        "funding_long_max": 0.0007,
        "spread_bps_max": 7,
        "max_pct_above_h1_ema20": 0.10,
        "max_pct_above_h1_ema50": 0.18,
        "parabolic_max_5m_run_pct": 0.08,
    },
    "stops": {
        "long_sl_atr_mult": 1.1,
        "long_tp": [{"R": 0.8, "frac": 0.5}, {"R": 1.5, "frac": 0.35}],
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


def clean_stats(**overrides) -> TodayStats:
    values = {
        "day_pnl": Decimal("0"),
        "day_loss_pct": 0.0,
        "week_loss_pct": 0.0,
        "consec_losses": 0,
        "trades_24h": 0,
        "last_entry_ts_ms": 0,
        "open_position": False,
        "drawdown_pct": 0.0,
        "open_positions": 0,
    }
    values.update(overrides)
    return TodayStats(**values)


def test_valid_long_signal_can_be_sized_without_execution() -> None:
    decision = LongSignal(CFG).check(long_snap(), Regime.BULL)

    assert decision.fire

    sizing = atr_position_size(
        equity=Decimal("10000"),
        entry_price=Decimal("105"),
        atr=Decimal("2"),
        atr_stop_mult=Decimal(str(decision.proposed_stop_atr_mult)),
        regime=decision.regime,
        side=decision.side,
        profit_factor=1.5,
        macro_event=decision.size_reduction_required,
    )

    assert sizing.size > 0
    assert sizing.risk_pct > 0
    assert not sizing.capped


def test_macro_signal_halves_risk_sizing() -> None:
    normal = LongSignal(CFG).check(long_snap(), Regime.BULL)
    macro = LongSignal(CFG).check(long_snap(macro_risk=True), Regime.BULL)

    normal_size = atr_position_size(
        equity=Decimal("10000"),
        entry_price=Decimal("105"),
        atr=Decimal("2"),
        atr_stop_mult=Decimal(str(normal.proposed_stop_atr_mult)),
        regime=normal.regime,
        side=normal.side,
        profit_factor=1.4,
        macro_event=normal.size_reduction_required,
    )
    macro_size = atr_position_size(
        equity=Decimal("10000"),
        entry_price=Decimal("105"),
        atr=Decimal("2"),
        atr_stop_mult=Decimal(str(macro.proposed_stop_atr_mult)),
        regime=macro.regime,
        side=macro.side,
        profit_factor=1.4,
        macro_event=macro.size_reduction_required,
    )

    assert normal.fire
    assert macro.fire
    assert macro.size_reduction_required
    assert macro_size.risk_pct == normal_size.risk_pct * 0.5
    assert abs(macro_size.size - (normal_size.size * Decimal("0.5"))) < Decimal("0.00000001")


def test_risk_caps_can_block_a_valid_signal() -> None:
    decision = LongSignal(CFG).check(long_snap(), Regime.BULL)
    caps = RiskCaps()

    allowed, reason = caps.can_open_new(
        decision.side,
        Decimal("10000"),
        clean_stats(open_position=True),
        now_ms=1_700_000_000_000,
    )

    assert decision.fire
    assert not allowed
    assert reason == "max_open_positions"


def test_market_precheck_blocks_signal_before_risk_sizing() -> None:
    decision = LongSignal(CFG).check(long_snap(spread_bps=10), Regime.BULL)

    assert not decision.fire
    assert decision.invalidation_reason == "market_precheck_failed"
