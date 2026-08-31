"""X_SIGNAL v0 AND-gate tests. Missing data must not fake a signal."""

from __future__ import annotations

from src.research.books.alt_short import check_alt_short
from src.research.books.x_signal import evaluate_x_signal


def _complete_alt_snap(**overrides):
    snap = {
        "asset": "SOL",
        "timestamp": 1,
        "btc_regime": "BTC_DOWN",
        "oi_rising": True,
        "funding": 0.0002,
        "funding_percentile": 80.0,
        "bearish_structure": True,
        "rel_volume": 2.0,
        "spread_bps": 2,
        "slippage_est_bps": 5,
        "price": 90,
        "h1_ema50": 100,
    }
    snap.update(overrides)
    return snap


def test_x_signal_and_requires_all_five_conditions() -> None:
    result = evaluate_x_signal(_complete_alt_snap())
    assert result.fire
    assert result.kind == "systemic"
    assert result.missing_data == ()


def test_x_signal_off_when_any_leg_fails() -> None:
    result = evaluate_x_signal(_complete_alt_snap(oi_rising=False, oi_elevated=False, oi_percentile=10))
    assert not result.fire
    assert "condition_2" in result.failed


def test_x_signal_missing_oi_returns_no_trade_and_logs_missing() -> None:
    result = evaluate_x_signal(_complete_alt_snap(oi_rising=None, oi_elevated=None, oi_percentile=None))
    assert not result.fire
    assert "oi" in result.missing_data


def test_x_signal_off_no_alt_trades() -> None:
    decision = check_alt_short(
        _complete_alt_snap(oi_rising=False, oi_elevated=False, oi_percentile=0.0), enabled=True
    )
    assert not decision.fire
    assert decision.side is None


def test_eth_excluded_from_alt_short_universe() -> None:
    decision = check_alt_short(_complete_alt_snap(asset="ETH"), enabled=True)
    assert not decision.fire
    assert decision.invalidation_reason == "alt_short_universe_excluded"


def test_idiosyncratic_kind_when_btc_up_and_rs_weak() -> None:
    result = evaluate_x_signal(_complete_alt_snap(btc_regime="BTC_UP", rs_percentile_vs_btc=5.0))
    assert result.fire
    assert result.kind == "idiosyncratic"
