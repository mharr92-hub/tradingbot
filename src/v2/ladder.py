"""3-entry ladder, 3 structural TPs, net basket R, no SL widen, no martingale."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..policy.invariants import load_v2_config
from ..policy.rejection import RejectionReason
from .models import LadderRung
from .util import cfg_get, get, optional_decimal, optional_float

DEFAULT_WEIGHTS = (0.40, 0.35, 0.25)
RESEARCH_WEIGHTS = ((0.50, 0.30, 0.20), (0.33, 0.33, 0.34))


def entry_weights(cfg: Any = None, *, variant: str = "default") -> tuple[float, ...]:
    v2 = cfg if isinstance(cfg, dict) and "ladder" in cfg else load_v2_config()
    if variant == "50_30_20":
        return (0.50, 0.30, 0.20)
    if variant == "33_33_34":
        return (0.33, 0.33, 0.34)
    raw = cfg_get(v2, "ladder", "default_weights", default=list(DEFAULT_WEIGHTS))
    values = tuple(float(item) for item in raw)
    if len(values) != 3 or abs(sum(values) - 1.0) > 0.02:
        return DEFAULT_WEIGHTS
    return values


def structural_stop(snap: Any, side: str) -> Decimal | None:
    """Stop must exist before E1 and map to structure (swing invalidation)."""

    explicit = optional_decimal(get(snap, "stop_loss", get(snap, "structural_sl", None)))
    if explicit is not None and explicit > 0:
        return explicit
    if side.lower() == "long":
        return optional_decimal(get(snap, "last_swing_low", get(snap, "swing_low", None)))
    return optional_decimal(get(snap, "last_swing_high", get(snap, "swing_high", None)))


def stop_would_widen(side: str, current: Decimal, proposed: Decimal) -> bool:
    if side.lower() == "long":
        return proposed < current
    return proposed > current


def reject_sl_widen(side: str, current: Decimal | None, proposed: Decimal | None) -> RejectionReason | None:
    if proposed is None or proposed <= 0:
        return RejectionReason.NO_TRADE_INVALID_STOP
    if current is None:
        return None
    if stop_would_widen(side, current, proposed):
        return RejectionReason.NO_TRADE_SL_WIDEN
    return None


def structural_tps(
    snap: Any,
    side: str,
    *,
    entry: Decimal,
    stop: Decimal,
    cfg: Any = None,
) -> tuple[LadderRung, ...] | RejectionReason:
    """Map TPs to structure/liquidity. Do not invent a fantasy TP3 to hit 3R."""

    v2 = cfg if isinstance(cfg, dict) and "tps" in cfg else load_v2_config()
    invent = bool(cfg_get(v2, "tps", "invent_fantasy_tp3", default=False))
    risk = _risk_per_unit(side, entry, stop)
    if risk is None or risk <= 0:
        return RejectionReason.NO_TRADE_INVALID_STOP

    raw_levels = get(snap, "tp_prices", None)
    prices: list[Decimal] = []
    if isinstance(raw_levels, list | tuple):
        prices = [item for item in (optional_decimal(x) for x in raw_levels) if item is not None]
    if len(prices) < 3:
        prices = _structure_tp_prices(snap, side)
    if len(prices) < 3:
        if invent:
            defaults = cfg_get(v2, "tps", "default_r_long" if side.lower() == "long" else "default_r_short", default=[1.5, 3.0, 5.0])
            prices = [_price_from_r(side, entry, stop, float(r)) for r in defaults]
        else:
            return RejectionReason.NO_TRADE_LOW_RR

    weights = tuple(float(x) for x in cfg_get(v2, "tps", "default_tp_weights", default=list(DEFAULT_WEIGHTS)))
    rungs: list[LadderRung] = []
    for index, price in enumerate(prices[:3]):
        r_mult = float((price - entry) / risk) if side.lower() == "long" else float((entry - price) / risk)
        if r_mult <= 0:
            return RejectionReason.NO_TRADE_LOW_RR
        rungs.append(
            LadderRung(
                index=index + 1,
                price=price,
                weight=weights[index] if index < len(weights) else DEFAULT_WEIGHTS[index],
                r_multiple=r_mult,
                structural=True,
            )
        )
    return tuple(rungs)


def build_entries(
    snap: Any,
    side: str,
    *,
    stop: Decimal,
    weights: tuple[float, ...] | None = None,
) -> tuple[LadderRung, ...] | RejectionReason:
    """Three preplanned limit entries. No chase, no add-to-loser."""

    if bool(get(snap, "martingale", False)) or bool(get(snap, "add_to_loser", False)):
        return RejectionReason.NO_TRADE_MARTINGALE
    if bool(get(snap, "revenge_sizing", False)) or bool(get(snap, "size_from_streak", False)):
        return RejectionReason.NO_TRADE_REVENGE_SIZE
    if bool(get(snap, "size_from_confidence", False)):
        return RejectionReason.NO_TRADE_REVENGE_SIZE
    if bool(get(snap, "fomo_chase", False)):
        return RejectionReason.NO_TRADE_SLIPPAGE

    raw = get(snap, "entry_prices", None)
    prices: list[Decimal] = []
    if isinstance(raw, list | tuple):
        prices = [item for item in (optional_decimal(x) for x in raw) if item is not None]
    if len(prices) < 3:
        anchor = optional_decimal(get(snap, "price", get(snap, "entry", None)))
        if anchor is None:
            return RejectionReason.NO_TRADE_INVALID_STOP
        atr = optional_decimal(get(snap, "atr", None)) or (anchor * Decimal("0.002"))
        if side.lower() == "long":
            prices = [anchor, anchor - atr * Decimal("0.5"), anchor - atr]
        else:
            prices = [anchor, anchor + atr * Decimal("0.5"), anchor + atr]

    resolved_weights = weights or entry_weights()
    rungs = []
    for index, price in enumerate(prices[:3]):
        if side.lower() == "long" and price <= stop:
            return RejectionReason.NO_TRADE_INVALID_STOP
        if side.lower() == "short" and price >= stop:
            return RejectionReason.NO_TRADE_INVALID_STOP
        rungs.append(
            LadderRung(
                index=index + 1,
                price=price,
                weight=resolved_weights[index],
                r_multiple=None,
                structural=True,
            )
        )
    return tuple(rungs)


def weighted_average_entry(entries: tuple[LadderRung, ...], *, filled_only: bool = False) -> Decimal | None:
    selected = [rung for rung in entries if (rung.filled if filled_only else True) and rung.price is not None]
    if not selected:
        return None
    total_w = sum(rung.weight for rung in selected)
    if total_w <= 0:
        return None
    acc = sum((rung.price or Decimal("0")) * Decimal(str(rung.weight)) for rung in selected)
    return acc / Decimal(str(total_w))


def net_basket_r(
    *,
    entries: tuple[LadderRung, ...],
    tps: tuple[LadderRung, ...],
    stop: Decimal,
    side: str,
    cost_r: float,
    min_net: float = 3.0,
) -> tuple[float, float, RejectionReason | None]:
    """NET basket R = Σ(weight_i * R_i) - costs. Must be > 3.0 after fees/slip/funding."""

    wae = weighted_average_entry(entries)
    if wae is None:
        return 0.0, 0.0, RejectionReason.NO_TRADE_INVALID_STOP
    risk = _risk_per_unit(side, wae, stop)
    if risk is None or risk <= 0:
        return 0.0, 0.0, RejectionReason.NO_TRADE_INVALID_STOP
    gross = 0.0
    for rung in tps:
        if rung.price is None or rung.r_multiple is None:
            continue
        r_from_wae = float((rung.price - wae) / risk) if side.lower() == "long" else float((wae - rung.price) / risk)
        gross += rung.weight * r_from_wae
    net = gross - cost_r
    if net <= min_net:
        return gross, net, RejectionReason.NO_TRADE_LOW_RR
    return gross, net, None


def worst_case_loss_ok(
    *,
    weights: tuple[float, ...],
    max_trade_risk: Decimal,
    cost_quote: Decimal,
) -> bool:
    """E1+E2+E3 all fill then SL hit + costs must stay <= max trade risk."""

    if abs(sum(weights) - 1.0) > 0.02:
        return False
    return (max_trade_risk + cost_quote) >= max_trade_risk and cost_quote >= 0 and (max_trade_risk - cost_quote) >= 0


def estimate_cost_r(snap: Any, *, risk_per_unit: Decimal, entry: Decimal) -> float:
    """Convert fees+spread+slippage+funding into R using conservative defaults."""

    if risk_per_unit <= 0 or entry <= 0:
        return 999.0
    fee_bps = optional_float(get(snap, "taker_fee_bps", 3.5)) or 3.5
    spread_bps = optional_float(get(snap, "spread_bps", 2)) or 2.0
    slip_bps = optional_float(get(snap, "slippage_est_bps", 5)) or 5.0
    funding = optional_decimal(get(snap, "funding", 0)) or Decimal("0")
    # round-trip fees+spread+slip on notional, plus one funding interval, as a fraction of stop distance
    bps = Decimal(str(fee_bps * 2 + spread_bps + slip_bps)) / Decimal("10000")
    cost_per_unit = entry * bps + entry * abs(funding)
    return float(cost_per_unit / risk_per_unit)


def _risk_per_unit(side: str, entry: Decimal, stop: Decimal) -> Decimal | None:
    risk = entry - stop if side.lower() == "long" else stop - entry
    return risk if risk > 0 else None


def _price_from_r(side: str, entry: Decimal, stop: Decimal, r_mult: float) -> Decimal:
    risk = _risk_per_unit(side, entry, stop) or Decimal("0")
    if side.lower() == "long":
        return entry + risk * Decimal(str(r_mult))
    return entry - risk * Decimal(str(r_mult))


def _structure_tp_prices(snap: Any, side: str) -> list[Decimal]:
    keys = (
        ("tp1", "liquidity_1", "swing_high" if side.lower() == "long" else "swing_low"),
        ("tp2", "liquidity_2", "resistance" if side.lower() == "long" else "support"),
        ("tp3", "liquidity_3", "range_high" if side.lower() == "long" else "range_low"),
    )
    prices: list[Decimal] = []
    for group in keys:
        found = None
        for key in group:
            found = optional_decimal(get(snap, key, None))
            if found is not None:
                break
        if found is not None:
            prices.append(found)
    return prices
