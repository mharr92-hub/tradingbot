"""Planning-only take-profit ladder helpers."""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Iterable, Literal

from ..exchange.orders import LiveOrderRefusal, PlannedOrder, TPLevel

SignalSide = Literal["long", "short"]

LONG_DEFAULT = ((0.8, 0.50), (1.5, 0.35), (2.5, 0.15))
SHORT_DEFAULT = ((0.6, 0.70), (1.2, 0.30))
CRASH_SHORT_DEFAULT = ((0.6, 0.60), (1.2, 0.25), (2.0, 0.15))


class TPLadder:
    """Build partial take-profit reduce-only limit plans."""

    def __init__(self, cfg: Any = None) -> None:
        self.cfg = cfg or {}

    def build_long(
        self,
        entry: Decimal,
        stop: Decimal,
        atr: Decimal | None = None,
        levels: Iterable[Any] | None = None,
    ) -> list[TPLevel]:
        """Compute long TP price = entry + R * (entry - stop)."""

        entry_price = _decimal(entry)
        stop_price = _decimal(stop)
        risk_per_unit = entry_price - stop_price
        if risk_per_unit <= 0:
            raise ValueError("long stop must be below entry")
        rungs = _levels(levels or _cfg(self.cfg, "long_tp", LONG_DEFAULT, section="stops"), LONG_DEFAULT)
        return [
            TPLevel(
                r_multiple=r,
                fraction=fraction,
                trigger_price=entry_price + (risk_per_unit * Decimal(str(r))),
            )
            for r, fraction in rungs
        ]

    def build_short(
        self,
        entry: Decimal,
        stop: Decimal,
        atr: Decimal | None = None,
        *,
        crash_mode: bool = False,
        levels: Iterable[Any] | None = None,
    ) -> list[TPLevel]:
        """Compute short TP price = entry - R * (stop - entry)."""

        entry_price = _decimal(entry)
        stop_price = _decimal(stop)
        risk_per_unit = stop_price - entry_price
        if risk_per_unit <= 0:
            raise ValueError("short stop must be above entry")
        default = CRASH_SHORT_DEFAULT if crash_mode else SHORT_DEFAULT
        cfg_key = "crash_short_tp" if crash_mode else "short_tp"
        rungs = _levels(levels or _cfg(self.cfg, cfg_key, default, section="stops"), default)
        return [
            TPLevel(
                r_multiple=r,
                fraction=fraction,
                trigger_price=entry_price - (risk_per_unit * Decimal(str(r))),
            )
            for r, fraction in rungs
        ]

    def build(
        self,
        side: SignalSide,
        entry: Decimal,
        stop: Decimal,
        *,
        crash_mode: bool = False,
        levels: Iterable[Any] | None = None,
    ) -> list[TPLevel]:
        """Build a side-specific TP ladder."""

        if side == "long":
            return self.build_long(entry, stop, levels=levels)
        if side == "short":
            return self.build_short(entry, stop, crash_mode=crash_mode, levels=levels)
        raise ValueError("side must be long or short")

    def apply(
        self,
        orders: Any,
        levels: list[TPLevel],
        total_size: Decimal,
        opposite_side: str,
    ) -> list[PlannedOrder]:
        """Return planned reduce-only TP orders through a planning interface only."""

        if hasattr(orders, "plan_tp_ladder"):
            return list(orders.plan_tp_ladder(levels, opposite_side, total_size))
        raise LiveOrderRefusal("TP apply is planning-only and requires plan_tp_ladder")


def _levels(raw: Iterable[Any], default: tuple[tuple[float, float], ...]) -> tuple[tuple[float, float], ...]:
    parsed: list[tuple[float, float]] = []
    for item in raw:
        if isinstance(item, dict):
            r_value = item.get("R", item.get("r", item.get("r_multiple")))
            fraction = item.get("frac", item.get("fraction"))
        else:
            r_value = item[0]
            fraction = item[1]
        if r_value is None or fraction is None:
            continue
        parsed.append((float(r_value), float(fraction)))
    return tuple(parsed) if parsed else default


def _cfg(cfg: Any, key: str, default: Any, *, section: str | None = None) -> Any:
    if cfg is None:
        return default
    source = cfg.get(section, cfg) if isinstance(cfg, dict) and section else cfg
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))
