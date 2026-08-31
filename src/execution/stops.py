"""Planning-only stop-loss helpers."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

SignalSide = Literal["long", "short"]


@dataclass(frozen=True)
class StopPlan:
    """A planned exchange-side stop to be placed in a future execution phase."""

    asset: str
    side: SignalSide
    trigger_price: Decimal
    atr: Decimal
    atr_mult: float
    reduce_only: bool = True
    exchange_side_required: bool = True
    phase: str = "planned_only"


def compute_long_stop(entry: Decimal, atr: Decimal, mult: float = 1.1) -> Decimal:
    """Return entry minus a clamped 1.0-1.2 ATR stop distance."""

    entry_price = _decimal(entry)
    atr_value = _decimal(atr)
    if entry_price <= 0 or atr_value <= 0:
        raise ValueError("entry and atr must be positive")
    return entry_price - (_clamp_mult(mult, "long") * atr_value)


def compute_short_stop(entry: Decimal, atr: Decimal, mult: float = 0.9) -> Decimal:
    """Return entry plus a clamped 0.8-1.0 ATR stop distance."""

    entry_price = _decimal(entry)
    atr_value = _decimal(atr)
    if entry_price <= 0 or atr_value <= 0:
        raise ValueError("entry and atr must be positive")
    return entry_price + (_clamp_mult(mult, "short") * atr_value)


def plan_stop(asset: str, side: SignalSide, entry: Decimal, atr: Decimal, mult: float) -> StopPlan:
    """Return a planned stop only; no order is sent."""

    normalized_side = side.lower()
    if normalized_side == "long":
        clamped = float(_clamp_mult(mult, "long"))
        trigger = compute_long_stop(entry, atr, clamped)
    elif normalized_side == "short":
        clamped = float(_clamp_mult(mult, "short"))
        trigger = compute_short_stop(entry, atr, clamped)
    else:
        raise ValueError("side must be long or short")
    return StopPlan(
        asset=asset,
        side=normalized_side,
        trigger_price=trigger,
        atr=_decimal(atr),
        atr_mult=clamped,
    )


def plan_trailing_stop(
    asset: str,
    side: SignalSide,
    reference_price: Decimal,
    atr: Decimal,
    mult: float,
) -> StopPlan:
    """Return an ATR trailing stop plan around the current reference price."""

    if side == "long":
        return plan_stop(asset, side, reference_price, atr, mult)
    return plan_stop(asset, side, reference_price, atr, mult)


def move_to_breakeven(orders: Any, position: Any, current_stop_oid: int) -> Decimal:
    """Return the planned breakeven stop price without cancelling/replacing orders."""

    return _decimal(_get(position, "entry_price", _get(position, "entry", 0)))


def trail_stop(
    orders: Any,
    position: Any,
    atr: Decimal,
    mult: float,
    highest_close: Decimal,
    current_stop_oid: int,
) -> Decimal:
    """Return the tighter planned long trailing stop without touching live orders."""

    current_stop = _decimal(_get(position, "stop_price", _get(position, "current_stop", 0)))
    proposed = compute_long_stop(highest_close, atr, mult)
    if current_stop <= 0:
        return proposed
    return max(current_stop, proposed)


def _clamp_mult(mult: float, side: SignalSide) -> Decimal:
    value = Decimal(str(mult))
    if side == "long":
        return max(Decimal("1.0"), min(Decimal("1.2"), value))
    return max(Decimal("0.8"), min(Decimal("1.0"), value))


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _get(source: Any, key: str, default: Any) -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)
