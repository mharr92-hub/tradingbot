"""Planning reconciliation helpers. Exchange state is treated as truth."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class ReconcileReport:
    """Result of a reconcile pass."""

    positions_matched: bool
    orders_matched: bool
    discrepancies: list[str]
    actions_taken: list[str]
    exchange_positions: list[Any] | None = None
    local_positions: list[Any] | None = None
    exchange_orders: list[Any] | None = None
    local_orders: list[Any] | None = None

    @property
    def ok(self) -> bool:
        """True when no divergence was detected."""

        return self.positions_matched and self.orders_matched and not self.discrepancies


class Reconciler:
    """Compare local planned/open state against mocked exchange truth."""

    def __init__(
        self,
        account: Any = None,
        orders: Any = None,
        store: Any = None,
        circuit: Any = None,
        asset: str = "HYPE",
    ) -> None:
        self.account = account
        self.orders = orders
        self.store = store
        self.circuit = circuit
        self.asset = asset

    def reconcile_positions(
        self,
        local_positions: list[Any] | None = None,
        exchange_positions: list[Any] | None = None,
    ) -> ReconcileReport:
        """Compare local positions to exchange truth; no exchange writes occur."""

        local = _filter_asset(local_positions if local_positions is not None else self._local_positions())
        exchange = _filter_asset(exchange_positions if exchange_positions is not None else self._exchange_positions())
        matched = _position_signatures(local) == _position_signatures(exchange)
        discrepancies: list[str] = []
        actions: list[str] = []
        if not matched:
            discrepancies.append("positions_mismatch")
            actions.append("sync_local_positions_to_exchange_truth")
        return ReconcileReport(
            positions_matched=matched,
            orders_matched=True,
            discrepancies=discrepancies,
            actions_taken=actions,
            exchange_positions=exchange,
            local_positions=local,
        )

    def reconcile_orders(
        self,
        local_orders: list[Any] | None = None,
        exchange_orders: list[Any] | None = None,
    ) -> ReconcileReport:
        """Compare local planned/open orders to exchange truth; no exchange writes occur."""

        local = _filter_asset(local_orders if local_orders is not None else self._local_orders())
        exchange = _filter_asset(exchange_orders if exchange_orders is not None else self._exchange_orders())
        matched = _order_signatures(local) == _order_signatures(exchange)
        discrepancies: list[str] = []
        actions: list[str] = []
        if not matched:
            discrepancies.append("orders_mismatch")
            actions.append("sync_local_orders_to_exchange_truth")
        return ReconcileReport(
            positions_matched=True,
            orders_matched=matched,
            discrepancies=discrepancies,
            actions_taken=actions,
            exchange_orders=exchange,
            local_orders=local,
        )

    def full_reconcile(self) -> ReconcileReport:
        """Run position/order comparison and flag missing exchange-side stops."""

        positions = self.reconcile_positions()
        orders = self.reconcile_orders()
        discrepancies = [*positions.discrepancies, *orders.discrepancies]
        actions = [*positions.actions_taken, *orders.actions_taken]

        exchange_positions = positions.exchange_positions or []
        exchange_orders = orders.exchange_orders or []
        if exchange_positions and not _has_stop_order(exchange_orders):
            discrepancies.append("missing_exchange_stop")
            actions.append("halt_until_stop_reconciled")
            self._halt("missing_exchange_stop")

        return ReconcileReport(
            positions_matched=positions.positions_matched,
            orders_matched=orders.orders_matched,
            discrepancies=discrepancies,
            actions_taken=actions,
            exchange_positions=exchange_positions,
            local_positions=positions.local_positions,
            exchange_orders=exchange_orders,
            local_orders=orders.local_orders,
        )

    def _exchange_positions(self) -> list[Any]:
        if self.account is None:
            return []
        if hasattr(self.account, "positions"):
            try:
                return list(self.account.positions())
            except TypeError:
                value = self.account.positions
                return list(value() if callable(value) else value)
        if hasattr(self.account, "get_positions"):
            return list(self.account.get_positions())
        return list(getattr(self.account, "exchange_positions", []))

    def _local_positions(self) -> list[Any]:
        if self.store is None:
            return []
        if hasattr(self.store, "get_open_positions"):
            return list(self.store.get_open_positions(self.asset))
        if hasattr(self.store, "positions"):
            value = self.store.positions
            return list(value() if callable(value) else value)
        return list(getattr(self.store, "local_positions", []))

    def _exchange_orders(self) -> list[Any]:
        if self.orders is None:
            return []
        if hasattr(self.orders, "open_orders"):
            value = self.orders.open_orders
            return list(value() if callable(value) else value)
        if hasattr(self.orders, "get_open_orders"):
            try:
                return list(self.orders.get_open_orders())
            except NotImplementedError:
                return []
        return list(getattr(self.orders, "exchange_orders", []))

    def _local_orders(self) -> list[Any]:
        if self.store is None:
            return []
        if hasattr(self.store, "query_open_orders"):
            return list(self.store.query_open_orders(self.asset))
        if hasattr(self.store, "orders"):
            value = self.store.orders
            return list(value() if callable(value) else value)
        return list(getattr(self.store, "local_orders", []))

    def _halt(self, reason: str) -> None:
        if self.circuit is None:
            return
        if hasattr(self.circuit, "transition"):
            try:
                self.circuit.transition("HALT", reason)
            except Exception:
                return
        elif hasattr(self.circuit, "halt"):
            self.circuit.halt(reason)


def _filter_asset(items: list[Any]) -> list[Any]:
    return [item for item in items if str(_get(item, "asset", _get(item, "coin", "HYPE"))).upper() == "HYPE"]


def _position_signatures(items: list[Any]) -> set[tuple[str, str, Decimal]]:
    return {
        (
            str(_get(item, "asset", _get(item, "coin", "HYPE"))).upper(),
            str(_get(item, "side", "flat")).lower(),
            abs(_decimal(_get(item, "size", _get(item, "szi", 0)))),
        )
        for item in items
        if _decimal(_get(item, "size", _get(item, "szi", 0))) != 0
    }


def _order_signatures(items: list[Any]) -> set[tuple[str, str, str, Decimal, bool]]:
    signatures = set()
    for item in items:
        cloid = str(_get(item, "cloid", _get(item, "client_order_id", "")))
        oid = str(_get(item, "oid", _get(item, "order_id", "")))
        identifier = cloid or oid
        signatures.add(
            (
                str(_get(item, "asset", _get(item, "coin", "HYPE"))).upper(),
                identifier,
                str(_get(item, "order_type", _get(item, "type", ""))).lower(),
                _decimal(_get(item, "size", _get(item, "sz", 0))),
                bool(_get(item, "reduce_only", _get(item, "reduceOnly", False))),
            )
        )
    return signatures


def _has_stop_order(items: list[Any]) -> bool:
    for item in items:
        order_type = str(_get(item, "order_type", _get(item, "type", ""))).lower()
        reduce_only = bool(_get(item, "reduce_only", _get(item, "reduceOnly", False)))
        trigger = _get(item, "trigger_price", _get(item, "triggerPx", None))
        if reduce_only and ("stop" in order_type or trigger is not None):
            return True
    return False


def _decimal(value: Any) -> Decimal:
    try:
        return value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception:
        return Decimal("0")


def _get(source: Any, key: str, default: Any) -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)
