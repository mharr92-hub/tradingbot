"""Unit tests for journal performance metrics (pure functions)."""
from __future__ import annotations

import math

from src.journal.metrics import (
    avg_win_loss,
    max_drawdown,
    metrics_snapshot,
    profit_factor,
    r_distribution,
    sharpe,
    sortino,
    win_rate,
)


def _trade(pnl: float, r: float, exit_ts_ms: int | None = 1) -> dict:
    return {"realized_pnl": pnl, "r_multiple": r, "exit_ts_ms": exit_ts_ms}


def test_profit_factor_basic() -> None:
    trades = [_trade(30, 2.0), _trade(20, 1.0), _trade(-20, -1.0)]
    assert profit_factor(trades) == 2.5


def test_profit_factor_no_losses_is_inf_and_empty_is_zero() -> None:
    assert profit_factor([_trade(10, 1.0)]) == math.inf
    assert profit_factor([]) == 0.0
    assert profit_factor([_trade(-5, -1.0)]) == 0.0


def test_win_rate_ignores_open_trades() -> None:
    trades = [_trade(10, 1.0), _trade(-5, -1.0), {"realized_pnl": None, "r_multiple": None}]
    assert win_rate(trades) == 0.5
    assert win_rate([]) == 0.0


def test_avg_win_loss_returns_positive_r_multiples() -> None:
    trades = [_trade(10, 2.0), _trade(10, 1.0), _trade(-5, -1.5)]
    avg_win, avg_loss = avg_win_loss(trades)
    assert avg_win == 1.5
    assert avg_loss == 1.5


def test_max_drawdown_peak_to_trough() -> None:
    assert max_drawdown([100, 120, 90, 110]) == (120 - 90) / 120
    assert max_drawdown([]) == 0.0
    assert max_drawdown([100, 105, 110]) == 0.0


def test_r_distribution_ordered_by_exit() -> None:
    trades = [_trade(10, 2.0, exit_ts_ms=300), _trade(-5, -1.0, exit_ts_ms=100)]
    assert r_distribution(trades) == [-1.0, 2.0]


def test_sharpe_and_sortino_guard_degenerate_inputs() -> None:
    assert sharpe([], 252) == 0.0
    assert sharpe([0.01], 252) == 0.0
    assert sharpe([0.01, 0.01, 0.01], 252) == 0.0  # zero variance
    assert sortino([0.02, 0.03], 252) == math.inf  # no downside, positive mean
    assert sharpe([0.02, -0.01, 0.03, -0.01], 252) > 0.0  # positive mean, real variance


def test_metrics_snapshot_aggregates() -> None:
    trades = [_trade(30, 2.0, exit_ts_ms=100), _trade(-10, -1.0, exit_ts_ms=200)]
    snap = metrics_snapshot(trades, equity_curve=[100, 130, 120], window="all")
    assert snap.window == "all"
    assert snap.trades == 2
    assert snap.pf == 3.0
    assert snap.win_rate == 0.5
    assert snap.ts_ms == 200
    assert snap.max_dd == (130 - 120) / 130
