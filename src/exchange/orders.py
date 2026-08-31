"""Order planning interfaces with explicit live-order safety refusals."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from .hl_client import HyperliquidClient

Side = Literal["buy", "sell"]
OrderType = Literal["market", "limit", "stop_market"]


class LiveOrderRefusal(NotImplementedError):
    """Raised when Phase 1B code attempts live order placement."""


@dataclass(frozen=True)
class Fill:
    """A confirmed fill returned by the exchange in a future live phase."""

    oid: int
    cloid: str
    price: Decimal
    size: Decimal
    side: Side
    ts_ms: int


@dataclass(frozen=True)
class OrderRef:
    """Reference to a future exchange order."""

    oid: int
    cloid: str


@dataclass(frozen=True)
class TPLevel:
    """One rung of a planned take-profit ladder."""

    r_multiple: float
    fraction: float
    trigger_price: Decimal


@dataclass(frozen=True)
class PlannedOrder:
    """A non-live order intent produced by the execution planner."""

    asset: str
    side: Side
    order_type: OrderType
    size: Decimal
    reduce_only: bool
    cloid: str
    limit_price: Decimal | None = None
    trigger_price: Decimal | None = None
    max_slippage_bps: int | None = None
    reason: str = "planned_only"


def make_cloid() -> str:
    """Generate a 128-bit hex client order id for future idempotency."""

    return uuid.uuid4().hex


class OrderManager:
    """Planning-only order surface.

    Any method that would touch the exchange raises LiveOrderRefusal in Phase 1B.
    The plan_* methods return dataclasses only and have no side effects.
    """

    def __init__(self, client: "HyperliquidClient | None" = None, asset: str = "HYPE") -> None:
        self.client = client
        self.asset = asset

    def plan_market(
        self,
        side: Side,
        size: Decimal,
        cloid: str | None = None,
        max_slippage_bps: int | None = None,
    ) -> PlannedOrder:
        """Return a planned market entry without sending anything."""

        return PlannedOrder(
            asset=self.asset,
            side=side,
            order_type="market",
            size=Decimal(str(size)),
            reduce_only=False,
            cloid=cloid or make_cloid(),
            max_slippage_bps=max_slippage_bps,
        )

    def plan_reduce_only_stop(
        self,
        side: Side,
        size: Decimal,
        trigger_price: Decimal,
        cloid: str | None = None,
    ) -> PlannedOrder:
        """Return a planned reduce-only stop without sending anything."""

        return PlannedOrder(
            asset=self.asset,
            side=side,
            order_type="stop_market",
            size=Decimal(str(size)),
            reduce_only=True,
            cloid=cloid or make_cloid(),
            trigger_price=Decimal(str(trigger_price)),
            reason="planned_stop_loss",
        )

    def plan_tp_ladder(
        self,
        levels: list[TPLevel] | tuple[TPLevel, ...],
        opposite_side: Side,
        total_size: Decimal,
    ) -> list[PlannedOrder]:
        """Return planned reduce-only limit exits for each TP level."""

        size = Decimal(str(total_size))
        return [
            PlannedOrder(
                asset=self.asset,
                side=opposite_side,
                order_type="limit",
                size=size * Decimal(str(level.fraction)),
                reduce_only=True,
                cloid=make_cloid(),
                limit_price=level.trigger_price,
                reason=f"planned_tp_{level.r_multiple}R",
            )
            for level in levels
        ]

    def place_market(
        self, side: Side, size: Decimal, cloid: str, max_slippage_bps: int
    ) -> Fill:
        """Refuse live IOC market order placement in Phase 1B."""

        raise LiveOrderRefusal("Live order placement is disabled in Phase 1B Step 8")

    def place_reduce_only_stop(
        self, side: Side, size: Decimal, trigger_price: Decimal, cloid: str
    ) -> OrderRef:
        """Refuse live reduce-only stop placement in Phase 1B."""

        raise LiveOrderRefusal("Live stop placement is disabled in Phase 1B Step 8")

    def place_tp_ladder(
        self, levels: list[TPLevel], opposite_side: Side, total_size: Decimal
    ) -> list[OrderRef]:
        """Refuse live reduce-only TP placement in Phase 1B."""

        raise LiveOrderRefusal("Live take-profit placement is disabled in Phase 1B Step 8")

    def cancel(self, oid: int) -> bool:
        """Refuse live cancellation in Phase 1B."""

        raise LiveOrderRefusal("Live order cancellation is disabled in Phase 1B Step 8")

    def cancel_all_for_asset(self) -> int:
        """Refuse live mass cancellation in Phase 1B."""

        raise LiveOrderRefusal("Live order cancellation is disabled in Phase 1B Step 8")

    def get_open_orders(self) -> list[OrderRef]:
        """Refuse live open-order reads through the trading surface in Phase 1B."""

        raise LiveOrderRefusal("Live order reads are disabled in Phase 1B Step 8; use mocked interfaces")
