"""Unit tests for planning-only execution lifecycle helpers."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from src.exchange.orders import LiveOrderRefusal, OrderManager
from src.execution.engine import Engine, ExecutionRejected, RiskDecision
from src.execution.stops import compute_long_stop, compute_short_stop
from src.execution.tp import TPLadder
from src.signals.filters import SignalDecision, TPLevel


def signal(
    *,
    side: str = "long",
    regime: str = "BULL",
    asset: str = "HYPE",
    stop_mult: float | None = None,
    tp_plan: tuple[TPLevel, ...] | None = None,
    crash_short: bool = False,
    parabolic_management_mode: bool = False,
    extra: dict[str, object] | None = None,
) -> SignalDecision:
    if stop_mult is None:
        stop_mult = 1.1 if side == "long" else 0.9
    if tp_plan is None:
        tp_plan = (
            (TPLevel(r=0.8, fraction=0.5), TPLevel(r=1.5, fraction=0.35), TPLevel(r=2.5, fraction=0.15))
            if side == "long"
            else (TPLevel(r=0.6, fraction=0.7), TPLevel(r=1.2, fraction=0.3))
        )
    return SignalDecision(
        fire=True,
        asset=asset,
        side=side,
        timestamp=1_700_000_000_000,
        regime=regime,
        confidence_score=85,
        reason_codes=("test_signal",),
        invalidation_reason=None,
        proposed_stop_atr_mult=stop_mult,
        proposed_tp_plan=tp_plan,
        snapshot_json=json.dumps(
            {"asset": asset, "source": "test", "x_signal_active": bool((extra or {}).get("x_signal_active"))}
        ),
        crash_short=crash_short,
        parabolic_management_mode=parabolic_management_mode,
        extra=extra,
    )


def risk(
    *,
    approved: bool = True,
    size: Decimal = Decimal("10"),
    entry_price: Decimal = Decimal("100"),
    atr: Decimal = Decimal("2"),
    reason: str = "ok",
) -> RiskDecision:
    return RiskDecision(
        approved=approved,
        proposed_size=size,
        entry_price=entry_price,
        atr=atr,
        reason=reason,
        snapshot={"approved": approved, "reason": reason},
    )


def test_stop_helpers_clamp_to_locked_atr_ranges() -> None:
    assert compute_long_stop(Decimal("100"), Decimal("2"), 1.5) == Decimal("97.6")
    assert compute_short_stop(Decimal("100"), Decimal("2"), 1.2) == Decimal("102.0")


def test_long_execution_plan() -> None:
    plan = Engine().build_plan(signal(), risk())

    assert plan.asset == "HYPE"
    assert plan.side == "long"
    assert plan.entry_type == "market"
    assert plan.planned_entry.side == "buy"
    assert plan.planned_entry.order_type == "market"
    assert plan.stop_loss.trigger_price == Decimal("97.8")
    assert plan.take_profit_plan[0].trigger_price == Decimal("101.76")
    assert all(order.reduce_only for order in plan.reduce_only_exits)
    assert plan.live_trading_enabled is False


def test_short_execution_plan() -> None:
    plan = Engine().build_plan(
        signal(side="short", regime="BEAR", asset="SOL", extra={"x_signal_active": True}),
        risk(),
    )

    assert plan.side == "short"
    assert plan.asset == "SOL"
    assert plan.planned_entry.side == "sell"
    assert plan.stop_loss.trigger_price == Decimal("101.8")
    assert plan.take_profit_plan[0].trigger_price == Decimal("98.92")
    assert plan.reduce_only_exits[0].side == "buy"


def test_hype_short_rejected_by_direction_policy() -> None:
    with pytest.raises(ExecutionRejected, match="direction_policy:hype_short_forbidden"):
        Engine().build_plan(signal(side="short", regime="BEAR"), risk())


def test_eth_signal_rejected_by_direction_policy() -> None:
    with pytest.raises(ExecutionRejected, match="direction_policy:eth_no_trade"):
        Engine().build_plan(signal(asset="ETH"), risk())


def test_alt_long_rejected_by_direction_policy() -> None:
    with pytest.raises(ExecutionRejected, match="direction_policy:alt_long_forbidden"):
        Engine().build_plan(signal(asset="SOL", side="long"), risk())


def test_crash_short_tp_plan_adds_runner() -> None:
    plan = Engine().build_plan(
        signal(
            side="short",
            regime="RISK_OFF",
            tp_plan=(),
            crash_short=True,
            asset="SOL",
            extra={"x_signal_active": True},
        ),
        risk(),
    )

    assert len(plan.take_profit_plan) == 3
    assert plan.take_profit_plan[-1].r_multiple == 2.0
    assert "crash_short_tp_plan" in plan.reason_codes


def test_parabolic_pyramid_plan_requires_profit_over_one_r() -> None:
    plan = Engine().build_plan(
        signal(regime="PARABOLIC", parabolic_management_mode=True),
        risk(size=Decimal("10")),
        position_snapshot={
            "original_size": Decimal("10"),
            "current_size": Decimal("10"),
            "unrealized_r": 1.2,
            "highest_close": Decimal("112"),
        },
    )

    assert plan.pyramid_plan is not None
    assert plan.pyramid_plan.eligible
    assert plan.pyramid_plan.add_size == Decimal("2.50")
    assert plan.pyramid_plan.max_exposure == Decimal("15.0")
    assert plan.pyramid_plan.trailing_stop is not None
    assert plan.pyramid_plan.trailing_stop.trigger_price == Decimal("110.0")


def test_risk_rejection_blocks_plan() -> None:
    with pytest.raises(ExecutionRejected, match="daily_loss_cap"):
        Engine().build_plan(signal(), risk(approved=False, reason="daily_loss_cap"))


def test_tp_ladder_defaults_match_strategy_identity() -> None:
    ladder = TPLadder()

    long_levels = ladder.build_long(Decimal("100"), Decimal("98"))
    short_levels = ladder.build_short(Decimal("100"), Decimal("102"))

    assert [(level.r_multiple, level.fraction) for level in long_levels] == [
        (0.8, 0.5),
        (1.5, 0.35),
        (2.5, 0.15),
    ]
    assert [(level.r_multiple, level.fraction) for level in short_levels] == [(0.6, 0.7), (1.2, 0.3)]


def test_orders_refuse_live_placement() -> None:
    orders = OrderManager(asset="HYPE")

    with pytest.raises(LiveOrderRefusal):
        orders.place_market("buy", Decimal("1"), "cloid", 10)
    with pytest.raises(LiveOrderRefusal):
        orders.place_reduce_only_stop("sell", Decimal("1"), Decimal("90"), "cloid")
    with pytest.raises(LiveOrderRefusal):
        orders.cancel(123)
