"""Performance metrics. Primary: profit factor + max drawdown.

Pure functions over closed-trade rows and equity curves. No I/O, no trading
behavior. A "closed" trade is one with a non-null ``realized_pnl``.
"""
from __future__ import annotations

import math
from typing import Any

from ..data.store import MetricsSnapshot


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _closed_pnls(trades: list[dict[str, Any]]) -> list[float]:
    pnls: list[float] = []
    for trade in trades:
        pnl = _to_float(trade.get("realized_pnl"))
        if pnl is not None:
            pnls.append(pnl)
    return pnls


def profit_factor(trades: list[dict[str, Any]]) -> float:
    """sum(wins) / abs(sum(losses)). Inf if profitable with no losses, 0.0 if no edge."""

    pnls = _closed_pnls(trades)
    gross_profit = sum(pnl for pnl in pnls if pnl > 0)
    gross_loss = abs(sum(pnl for pnl in pnls if pnl < 0))
    if gross_loss == 0:
        return math.inf if gross_profit > 0 else 0.0
    return gross_profit / gross_loss


def win_rate(trades: list[dict[str, Any]]) -> float:
    """Count(wins) / count(closed trades). 0.0 when there are no closed trades."""

    pnls = _closed_pnls(trades)
    if not pnls:
        return 0.0
    wins = sum(1 for pnl in pnls if pnl > 0)
    return wins / len(pnls)


def avg_win_loss(trades: list[dict[str, Any]]) -> tuple[float, float]:
    """Returns (avg_win_r, avg_loss_r) — both positive numbers, in R-multiples."""

    wins: list[float] = []
    losses: list[float] = []
    for trade in trades:
        pnl = _to_float(trade.get("realized_pnl"))
        r = _to_float(trade.get("r_multiple"))
        if pnl is None or r is None:
            continue
        if pnl > 0:
            wins.append(r)
        elif pnl < 0:
            losses.append(abs(r))
    avg_win = sum(wins) / len(wins) if wins else 0.0
    avg_loss = sum(losses) / len(losses) if losses else 0.0
    return (avg_win, avg_loss)


def max_drawdown(equity_curve: list[float]) -> float:
    """Peak-to-trough %, expressed as a positive fraction (0.12 = 12%)."""

    peak = -math.inf
    max_dd = 0.0
    for point in equity_curve:
        value = _to_float(point)
        if value is None:
            continue
        if value > peak:
            peak = value
        if peak > 0:
            drawdown = (peak - value) / peak
            if drawdown > max_dd:
                max_dd = drawdown
    return max_dd


def sharpe(returns: list[float], periods_per_year: int) -> float:
    """Annualized Sharpe ratio. 0.0 when undefined (fewer than 2 points or zero variance)."""

    values = [r for r in (_to_float(item) for item in returns) if r is not None]
    if len(values) < 2 or periods_per_year <= 0:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    std = math.sqrt(variance)
    if std == 0:
        return 0.0
    return (mean / std) * math.sqrt(periods_per_year)


def sortino(returns: list[float], periods_per_year: int) -> float:
    """Annualized Sortino ratio (downside-deviation denominator)."""

    values = [r for r in (_to_float(item) for item in returns) if r is not None]
    if len(values) < 2 or periods_per_year <= 0:
        return 0.0
    mean = sum(values) / len(values)
    downside = [value for value in values if value < 0]
    if not downside:
        return math.inf if mean > 0 else 0.0
    downside_var = sum(value**2 for value in downside) / len(values)
    downside_dev = math.sqrt(downside_var)
    if downside_dev == 0:
        return 0.0
    return (mean / downside_dev) * math.sqrt(periods_per_year)


def r_distribution(trades: list[dict[str, Any]]) -> list[float]:
    """List of R-multiples for each closed trade, ordered by exit time when available."""

    closed: list[tuple[int, float]] = []
    for trade in trades:
        pnl = _to_float(trade.get("realized_pnl"))
        r = _to_float(trade.get("r_multiple"))
        if pnl is None or r is None:
            continue
        exit_ts = trade.get("exit_ts_ms")
        order = int(exit_ts) if isinstance(exit_ts, (int, float)) else 0
        closed.append((order, r))
    closed.sort(key=lambda item: item[0])
    return [r for _, r in closed]


def metrics_snapshot(
    trades: list[dict[str, Any]], equity_curve: list[float], window: str
) -> MetricsSnapshot:
    """Aggregate all metrics into one snapshot row for storage."""

    avg_win_r, avg_loss_r = avg_win_loss(trades)
    closed = _closed_pnls(trades)
    exit_times = [
        int(trade["exit_ts_ms"])
        for trade in trades
        if isinstance(trade.get("exit_ts_ms"), (int, float))
    ]
    return MetricsSnapshot(
        ts_ms=max(exit_times) if exit_times else 0,
        window=window,
        pf=profit_factor(trades),
        win_rate=win_rate(trades),
        avg_win_r=avg_win_r,
        avg_loss_r=avg_loss_r,
        max_dd=max_drawdown(equity_curve),
        sharpe=sharpe(r_distribution(trades), periods_per_year=252),
        sortino=sortino(r_distribution(trades), periods_per_year=252),
        trades=len(closed),
    )
