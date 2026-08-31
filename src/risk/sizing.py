"""ATR-based position sizing and leverage caps."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

Side = Literal["long", "short"]

ZERO = Decimal("0")


@dataclass(frozen=True)
class SizingResult:
    """Position sizing result in base-asset units."""

    size: Decimal
    uncapped_size: Decimal
    risk_pct: float
    risk_amount: Decimal
    stop_distance: Decimal
    leverage_cap: float
    notional: Decimal
    capped: bool
    mode: str


def size_from_risk(
    equity: Decimal, risk_pct: float, stop_distance: Decimal, entry_price: Decimal
) -> Decimal:
    """Return base-asset size from account risk and stop distance."""

    if equity <= 0 or risk_pct <= 0 or stop_distance <= 0 or entry_price <= 0:
        return ZERO
    return (equity * Decimal(str(risk_pct))) / stop_distance


def cap_by_leverage(
    size: Decimal, mid_price: Decimal, max_leverage: float, equity: Decimal
) -> Decimal:
    """Shrink size so notional stays within equity * max_leverage."""

    if size <= 0 or mid_price <= 0 or max_leverage <= 0 or equity <= 0:
        return ZERO
    max_notional = equity * Decimal(str(max_leverage))
    notional = size * mid_price
    if notional <= max_notional:
        return size
    return max_notional / mid_price


def risk_pct_for_regime(regime: str, side: Side, *, crash_mode: bool = False) -> float:
    """Return locked Step 6 risk-per-trade for a side and regime."""

    normalized = regime.upper()
    if side == "long":
        if normalized in {"STRONG_BULL", "PARABOLIC"}:
            return 0.015
        if normalized == "BULL":
            return 0.010
        if normalized == "CHOP":
            return 0.003
        return 0.0

    if normalized == "RISK_OFF" and crash_mode:
        return 0.0075
    if normalized in {"BEAR", "RISK_OFF"}:
        return 0.005
    return 0.0


def dynamic_risk_multiplier(profit_factor: float | None) -> tuple[str, float]:
    """Return dynamic risk mode and multiplier from rolling profit factor."""

    if profit_factor is None or profit_factor < 1.2:
        return ("defensive", 0.50)
    if profit_factor < 1.5:
        return ("normal", 1.00)
    if profit_factor < 1.8:
        return ("aggressive", 1.25)
    return ("max", 1.50)


def leverage_cap_for_stage(equity: Decimal, regime: str, *, parabolic: bool = False) -> float:
    """Return capital-stage leverage ceiling."""

    normalized = regime.upper()
    is_parabolic = parabolic or normalized == "PARABOLIC"

    if equity < Decimal("1000"):
        cap = 3.0 if is_parabolic or normalized == "STRONG_BULL" else 2.0
    elif equity < Decimal("10000"):
        cap = 5.0 if is_parabolic or normalized == "STRONG_BULL" else 3.0
    else:
        cap = 10.0 if is_parabolic else 5.0

    if normalized == "RISK_OFF":
        return min(cap, 2.0)
    return cap


def atr_position_size(
    *,
    equity: Decimal,
    entry_price: Decimal,
    atr: Decimal,
    atr_stop_mult: Decimal,
    regime: str,
    side: Side,
    profit_factor: float | None = None,
    macro_event: bool = False,
    crash_mode: bool = False,
) -> SizingResult:
    """Compute ATR-stop position size, dynamic PF scaling, macro reduction, and leverage cap."""

    stop_distance = atr * atr_stop_mult
    base_risk_pct = risk_pct_for_regime(regime, side, crash_mode=crash_mode)
    mode, multiplier = dynamic_risk_multiplier(profit_factor)
    risk_pct = base_risk_pct * multiplier
    if macro_event:
        risk_pct *= 0.50

    uncapped_size = size_from_risk(equity, risk_pct, stop_distance, entry_price)
    leverage_cap = leverage_cap_for_stage(equity, regime, parabolic=regime.upper() == "PARABOLIC")
    size = cap_by_leverage(uncapped_size, entry_price, leverage_cap, equity)
    return SizingResult(
        size=size,
        uncapped_size=uncapped_size,
        risk_pct=risk_pct,
        risk_amount=equity * Decimal(str(risk_pct)),
        stop_distance=stop_distance,
        leverage_cap=leverage_cap,
        notional=size * entry_price,
        capped=size < uncapped_size,
        mode=mode,
    )
