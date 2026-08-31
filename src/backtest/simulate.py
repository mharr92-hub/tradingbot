"""Fill simulator for research books. Planning-only; no live orders."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..execution.engine import Engine, ExecutionRejected, RiskDecision
from ..policy.btc_regime import BtcRegime
from ..risk.sizing import atr_position_size
from ..signals.filters import SignalDecision
from .costs import CostsConfig, net_pnl_after_costs, slippage_model
from .engine import BacktestTrade

STARTING_EQUITY = Decimal("10000")


def simulate_decisions(
    features: dict[str, Any],
    decisions: list[SignalDecision | None],
    *,
    cfg: Any,
    costs: CostsConfig,
    btc_regimes: list[BtcRegime] | None = None,
    funding: list[tuple[int, Decimal]] | None = None,
    flatten_when_btc_not_up: bool = False,
) -> list[BacktestTrade]:
    """Simulate fills from already-gated signal decisions."""

    equity = STARTING_EQUITY
    trades: list[BacktestTrade] = []
    open_trade: dict[str, Any] | None = None
    planner = Engine(cfg=cfg)
    n = len(features.get("close", []))
    funding = funding or []

    for index in range(1, n):
        if open_trade is not None:
            exit_price, exit_reason = _maybe_exit(
                open_trade, features, index, btc_regimes, flatten_when_btc_not_up
            )
            if exit_price is not None:
                trade = _close_trade(open_trade, features, index, exit_price, exit_reason, costs, funding)
                trades.append(trade)
                equity += trade.net_pnl
                open_trade = None
            continue

        decision = decisions[index] if index < len(decisions) else None
        if decision is None or not decision.fire or decision.side not in {"long", "short"}:
            continue
        atr_value = features["atr"][index]
        if atr_value <= 0:
            continue
        sizing = atr_position_size(
            equity=max(equity, Decimal("100")),
            entry_price=features["close"][index],
            atr=atr_value,
            atr_stop_mult=Decimal(str(decision.proposed_stop_atr_mult)),
            regime=decision.regime,
            side=decision.side,
            profit_factor=None,
            macro_event=decision.size_reduction_required,
            crash_mode=decision.crash_short,
        )
        if sizing.size <= 0:
            continue
        risk = RiskDecision(
            approved=True,
            proposed_size=sizing.size,
            entry_price=features["close"][index],
            atr=atr_value,
            reason=sizing.mode,
            snapshot={"risk_pct": sizing.risk_pct},
        )
        try:
            plan = planner.build_plan(
                decision, risk, {"entry_price": features["close"][index], "atr": atr_value}
            )
        except ExecutionRejected:
            continue
        open_trade = {
            "asset": plan.asset,
            "side": decision.side,
            "regime": decision.regime,
            "entry_ts_ms": features["ts_ms"][index],
            "entry_price": features["close"][index],
            "size": plan.proposed_size,
            "stop": plan.stop_loss.trigger_price,
            "tp": plan.take_profit_plan[0].trigger_price if plan.take_profit_plan else None,
            "risk_amount": sizing.risk_amount,
            "rel_volume": features["rel_volume"][index],
        }

    if open_trade is not None:
        last_index = n - 1
        trades.append(
            _close_trade(
                open_trade,
                features,
                last_index,
                features["close"][last_index],
                "end_of_window",
                costs,
                funding,
            )
        )
    return trades


def _maybe_exit(
    open_trade: dict[str, Any],
    features: dict[str, Any],
    index: int,
    btc_regimes: list[BtcRegime] | None,
    flatten_when_btc_not_up: bool,
) -> tuple[Decimal | None, str]:
    side = open_trade["side"]
    high = features["high"][index]
    low = features["low"][index]
    close = features["close"][index]
    stop = open_trade["stop"]
    tp = open_trade["tp"]
    if side == "long":
        if low <= stop:
            return stop, "stop_loss"
        if tp is not None and high >= tp:
            return tp, "take_profit"
        if (
            flatten_when_btc_not_up
            and btc_regimes is not None
            and index < len(btc_regimes)
            and btc_regimes[index] is not BtcRegime.UP
        ):
            return close, "regime_flat"
    else:
        if high >= stop:
            return stop, "stop_loss"
        if tp is not None and low <= tp:
            return tp, "take_profit"
        if (
            flatten_when_btc_not_up
            and btc_regimes is not None
            and index < len(btc_regimes)
            and btc_regimes[index] in {BtcRegime.CHOP, BtcRegime.UNKNOWN}
        ):
            return close, "regime_flat"
    return None, ""


def _close_trade(
    open_trade: dict[str, Any],
    features: dict[str, Any],
    index: int,
    exit_price: Decimal,
    exit_reason: str,
    costs: CostsConfig,
    funding: list[tuple[int, Decimal]],
) -> BacktestTrade:
    entry_ts = int(open_trade["entry_ts_ms"])
    exit_ts = int(features["ts_ms"][index])
    holding_hours = max(0.0, (exit_ts - entry_ts) / 3_600_000)
    entry_price = open_trade["entry_price"]
    size = open_trade["size"]
    slippage_bps = slippage_model(
        {"size": size * entry_price, "volatility_relative": float(open_trade.get("rel_volume") or 1)},
        costs,
    )
    net, cost_breakdown = net_pnl_after_costs(
        side=open_trade["side"],
        entry_price=entry_price,
        exit_price=exit_price,
        size=size,
        costs=costs,
        holding_hours=holding_hours,
        funding_rate=_funding_at(funding, exit_ts),
        slippage_bps=slippage_bps,
    )
    risk_amount = open_trade["risk_amount"]
    r_multiple = float(net / risk_amount) if risk_amount else 0.0
    return BacktestTrade(
        asset=open_trade["asset"],
        side=open_trade["side"],
        regime=open_trade["regime"],
        entry_ts_ms=entry_ts,
        exit_ts_ms=exit_ts,
        entry_price=entry_price,
        exit_price=exit_price,
        size=size,
        net_pnl=net,
        costs=cost_breakdown.total,
        r_multiple=r_multiple,
        exit_reason=exit_reason,
    )


def _funding_at(funding: list[tuple[int, Decimal]], ts_ms: int) -> Decimal | None:
    current: Decimal | None = None
    for point_ts, rate in funding:
        if point_ts > ts_ms:
            break
        current = rate
    return current
