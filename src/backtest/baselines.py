"""Baselines every research book must beat after costs.

BTC: buy-and-hold / unconditional drift + random entries + MA/trend hold
HYPE: buy-and-hold / unconditional drift + random + costs
ALT: CASH (losing less than longs is not alpha) + random shorts + costs
"""

from __future__ import annotations

import random
from decimal import Decimal
from typing import Any, Literal

from ..journal.metrics import sharpe, sortino
from ..policy.btc_regime import BtcRegime
from ..signals.filters import SignalDecision, TPLevel
from .costs import CostsConfig, net_pnl_after_costs
from .engine import BacktestTrade, compute_metrics
from .simulate import STARTING_EQUITY, simulate_decisions

BookKind = Literal["BTC_LONG", "HYPE_LONG", "ALT_SHORT"]


def baseline_report(
    features: dict[str, Any],
    *,
    book: BookKind,
    strategy_trades: list[BacktestTrade],
    cfg: Any,
    costs: CostsConfig,
    btc_regimes: list[BtcRegime] | None = None,
    seed: int = 42,
) -> dict[str, Any]:
    """Compare strategy fills to frozen baselines on the same window."""

    side = "short" if book == "ALT_SHORT" else "long"
    n_strategy = len(strategy_trades)
    buy_hold = buy_and_hold_trade(features, costs, side="long") if book != "ALT_SHORT" else []
    cash: list[BacktestTrade] = []
    random_trades = random_entry_trades(
        features,
        n=n_strategy,
        side=side,
        cfg=cfg,
        costs=costs,
        btc_regimes=btc_regimes,
        seed=seed,
    )
    trend_hold = ma_trend_hold_trades(features, costs) if book == "BTC_LONG" else []
    drift = _unconditional_drift(features, side="long" if book != "ALT_SHORT" else "short")
    return {
        "strategy": research_metrics(strategy_trades, features),
        "random": research_metrics(random_trades, features),
        "buy_and_hold": research_metrics(buy_hold, features),
        "unconditional_drift": drift,
        "ma_trend_hold": research_metrics(trend_hold, features) if book == "BTC_LONG" else None,
        "cash": research_metrics(cash, features),
        "notes": _notes(book),
    }


def buy_and_hold_trade(
    features: dict[str, Any],
    costs: CostsConfig,
    *,
    side: str = "long",
) -> list[BacktestTrade]:
    """One round-trip from first to last close, with costs."""

    closes = features.get("close", [])
    ts = features.get("ts_ms", [])
    if len(closes) < 2:
        return []
    entry = closes[0]
    exit_price = closes[-1]
    size = Decimal("1")
    holding_hours = max(0.0, (int(ts[-1]) - int(ts[0])) / 3_600_000)
    net, breakdown = net_pnl_after_costs(
        side=side,
        entry_price=entry,
        exit_price=exit_price,
        size=size,
        costs=costs,
        holding_hours=holding_hours,
    )
    r_multiple = float(net / max(entry * Decimal("0.01"), Decimal("0.0001")))
    return [
        BacktestTrade(
            asset=str(features.get("asset", "UNKNOWN")),
            side=side,
            regime="HOLD",
            entry_ts_ms=int(ts[0]),
            exit_ts_ms=int(ts[-1]),
            entry_price=entry,
            exit_price=exit_price,
            size=size,
            net_pnl=net,
            costs=breakdown.total,
            r_multiple=r_multiple,
            exit_reason="buy_and_hold",
        )
    ]


def ma_trend_hold_trades(features: dict[str, Any], costs: CostsConfig) -> list[BacktestTrade]:
    """BTC benchmark: long when close > EMA50, otherwise flat."""

    closes = features.get("close", [])
    ema50 = features.get("ema50") or features.get("trend_1h", {}).get("ema50", [])
    if not closes or not ema50:
        return []
    decisions: list[SignalDecision | None] = []
    in_pos = False
    for index, close in enumerate(closes):
        average = ema50[index] if index < len(ema50) else close
        want = close > average and average > 0
        if want and not in_pos:
            decisions.append(_hold_decision(features, index, "long"))
            in_pos = True
        else:
            decisions.append(None)
            if not want:
                in_pos = False
    return simulate_decisions(features, decisions, cfg={}, costs=costs, flatten_when_btc_not_up=False)


def random_entry_trades(
    features: dict[str, Any],
    *,
    n: int,
    side: str,
    cfg: Any,
    costs: CostsConfig,
    btc_regimes: list[BtcRegime] | None,
    seed: int,
) -> list[BacktestTrade]:
    """Same trade count as strategy, random timestamps, same side, costs on."""

    length = len(features.get("close", []))
    if n <= 0 or length < 30:
        return []
    rng = random.Random(seed)
    start = min(30, length - 1)
    pool = list(range(start, length))
    if not pool:
        return []
    picks = sorted(rng.sample(pool, k=min(n, len(pool))))
    decisions: list[SignalDecision | None] = [None] * length
    for index in picks:
        decisions[index] = _hold_decision(features, index, side)
    return simulate_decisions(
        features,
        decisions,
        cfg=cfg or {},
        costs=costs,
        btc_regimes=btc_regimes,
        flatten_when_btc_not_up=False,
    )


def research_metrics(trades: list[BacktestTrade], features: dict[str, Any] | None = None) -> dict[str, Any]:
    """Required comparison metrics including sample size N."""

    base = compute_metrics(trades)
    r_values = [trade.r_multiple for trade in trades]
    pnls = [float(trade.net_pnl) for trade in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    tail = sorted(losses)[: max(1, len(losses) // 10)] if losses else []
    bars = len(features.get("close", [])) if features else 0
    span_ms = 0
    if trades:
        span_ms = max(trade.exit_ts_ms for trade in trades) - min(trade.entry_ts_ms for trade in trades)
    weeks = max(span_ms / (7 * 24 * 60 * 60 * 1000), 1e-9)
    net = sum((trade.net_pnl for trade in trades), Decimal("0"))
    avg_r = sum(r_values) / len(r_values) if r_values else 0.0
    periods = 252
    return {
        **base,
        "n": len(trades),
        "net_pnl": float(net),
        "net_return": float(net / STARTING_EQUITY),
        "average_r": avg_r,
        "tail_loss_mean": sum(tail) / len(tail) if tail else 0.0,
        "tail_loss_min": min(tail) if tail else 0.0,
        "trade_frequency_per_week": len(trades) / weeks if trades else 0.0,
        "bars": bars,
        "sharpe": sharpe(r_values, periods) if r_values else 0.0,
        "sortino": sortino(r_values, periods) if r_values else 0.0,
        "gross_profit": float(sum(wins)) if wins else 0.0,
        "gross_loss": float(sum(losses)) if losses else 0.0,
    }


def _unconditional_drift(features: dict[str, Any], *, side: str) -> dict[str, Any]:
    closes = features.get("close", [])
    if len(closes) < 2 or closes[0] == 0:
        return {"n": 0, "net_return": 0.0, "note": "insufficient_prices"}
    move = (closes[-1] / closes[0]) - Decimal("1")
    if side == "short":
        move = -move
    return {
        "n": 1,
        "net_return": float(move),
        "note": "price_change_without_timing_or_costs",
    }


def _hold_decision(features: dict[str, Any], index: int, side: str) -> SignalDecision:
    extra = {"x_signal_active": side == "short", "book": "BASELINE"}
    return SignalDecision(
        fire=True,
        asset=str(features.get("asset", "HYPE")),
        side=side,  # type: ignore[arg-type]
        timestamp=int(features["ts_ms"][index]),
        regime="BULL" if side == "long" else "BEAR",
        confidence_score=50.0,
        reason_codes=("baseline",),
        invalidation_reason=None,
        proposed_stop_atr_mult=1.1 if side == "long" else 0.9,
        proposed_tp_plan=(TPLevel(r=1.0, fraction=1.0),),
        snapshot_json="{}",
        extra=extra,
    )


def _notes(book: BookKind) -> str:
    if book == "ALT_SHORT":
        return "Shorts must beat CASH after costs. Losing less than longs is not alpha."
    if book == "HYPE_LONG":
        return "A long that only captures bull drift is NOT alpha versus buy-and-hold after costs."
    return "BTC_LONG must beat buy-and-hold, unconditional drift, random, and MA/trend hold after costs."
