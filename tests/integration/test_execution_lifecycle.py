"""Integration tests for planned execution lifecycle without live orders."""
from __future__ import annotations

from decimal import Decimal

from src.exchange.orders import OrderManager, PlannedOrder
from src.execution.engine import Engine, RiskDecision
from src.execution.reconcile import Reconciler
from src.signals.filters import SignalDecision, TPLevel


class RecordingOrders:
    def __init__(self) -> None:
        self.asset = "HYPE"
        self.planner = OrderManager(asset="HYPE")
        self.plan_calls: list[str] = []
        self.live_calls: list[str] = []
        self.open_orders: list[PlannedOrder] = []

    def plan_market(self, *args, **kwargs):
        self.plan_calls.append("plan_market")
        return self.planner.plan_market(*args, **kwargs)

    def plan_reduce_only_stop(self, *args, **kwargs):
        self.plan_calls.append("plan_reduce_only_stop")
        order = self.planner.plan_reduce_only_stop(*args, **kwargs)
        self.open_orders.append(order)
        return order

    def plan_tp_ladder(self, *args, **kwargs):
        self.plan_calls.append("plan_tp_ladder")
        orders = self.planner.plan_tp_ladder(*args, **kwargs)
        self.open_orders.extend(orders)
        return orders

    def place_market(self, *args, **kwargs):
        self.live_calls.append("place_market")
        raise AssertionError("live placement should not be called")


class FakeAccount:
    def __init__(self, positions):
        self._positions = positions

    def positions(self):
        return self._positions


class FakeStore:
    def __init__(self, positions=None, orders=None):
        self.positions = positions or []
        self.orders = orders or []


class FakeCircuit:
    def __init__(self) -> None:
        self.transitions: list[tuple[str, str]] = []

    def transition(self, state: str, reason: str) -> None:
        self.transitions.append((state, reason))


def make_signal() -> SignalDecision:
    return SignalDecision(
        fire=True,
        asset="HYPE",
        side="long",
        timestamp=1_700_000_000_000,
        regime="BULL",
        confidence_score=80,
        reason_codes=("integration_signal",),
        invalidation_reason=None,
        proposed_stop_atr_mult=1.1,
        proposed_tp_plan=(TPLevel(r=0.8, fraction=0.5), TPLevel(r=1.5, fraction=0.35)),
        snapshot_json='{"asset":"HYPE","source":"integration"}',
    )


def make_risk() -> RiskDecision:
    return RiskDecision(
        approved=True,
        proposed_size=Decimal("4"),
        entry_price=Decimal("100"),
        atr=Decimal("2"),
        reason="ok",
        snapshot={"risk": "ok"},
    )


def test_execution_lifecycle_builds_plan_without_live_side_effects() -> None:
    orders = RecordingOrders()
    plan = Engine(orders=orders).build_plan(make_signal(), make_risk())

    assert plan.planned_entry.order_type == "market"
    assert plan.planned_entry.reduce_only is False
    assert len(plan.reduce_only_exits) == 3
    assert orders.plan_calls == ["plan_market", "plan_reduce_only_stop", "plan_tp_ladder"]
    assert orders.live_calls == []


def test_reconciliation_detects_position_and_order_mismatch() -> None:
    exchange_stop = OrderManager(asset="HYPE").plan_reduce_only_stop("sell", Decimal("10"), Decimal("95"))
    reconciler = Reconciler(
        account=FakeAccount([{"asset": "HYPE", "side": "long", "size": Decimal("10")}]),
        orders=type("ExchangeOrders", (), {"open_orders": [exchange_stop]})(),
        store=FakeStore(
            positions=[{"asset": "HYPE", "side": "long", "size": Decimal("5")}],
            orders=[],
        ),
        asset="HYPE",
    )

    positions = reconciler.reconcile_positions()
    orders = reconciler.reconcile_orders()

    assert not positions.positions_matched
    assert "positions_mismatch" in positions.discrepancies
    assert not orders.orders_matched
    assert "orders_mismatch" in orders.discrepancies


def test_full_reconcile_flags_missing_stop_and_halts() -> None:
    circuit = FakeCircuit()
    reconciler = Reconciler(
        account=FakeAccount([{"asset": "HYPE", "side": "long", "size": Decimal("10")}]),
        orders=type("ExchangeOrders", (), {"open_orders": []})(),
        store=FakeStore(positions=[{"asset": "HYPE", "side": "long", "size": Decimal("10")}], orders=[]),
        circuit=circuit,
        asset="HYPE",
    )

    report = reconciler.full_reconcile()

    assert "missing_exchange_stop" in report.discrepancies
    assert "halt_until_stop_reconciled" in report.actions_taken
    assert circuit.transitions == [("HALT", "missing_exchange_stop")]
