"""Adaptive liquidation metric + chronological FLIP (not magnitude alone).

Missing liquidation is NOT zero. Magnitude without reclaim/rejection is NOT a flip.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from decimal import Decimal
from statistics import mean, pstdev
from typing import Any

from ..data.store import LiquidationEvent
from ..policy.direction import normalize_asset
from ..policy.invariants import load_v2_config
from .models import LiquidationFields, empty_liquidation
from .util import cfg_get, get, optional_decimal, optional_float, optional_int


def classify_liq_side(raw_side: str | None) -> str | None:
    """Map collector sides onto long-liq vs short-liq.

    Long liquidations = longs closed (sell / long).
    Short liquidations = shorts closed (buy / short).
    """

    if raw_side is None:
        return None
    text = str(raw_side).strip().lower()
    if text in {"long", "sell", "s", "a", "ask"}:
        return "long"
    if text in {"short", "buy", "b", "bid"}:
        return "short"
    return None


def percentile_rank(value: float, sample: list[float]) -> float | None:
    if not sample:
        return None
    below = sum(1 for item in sample if item < value)
    return 100.0 * below / len(sample)


def z_score(value: float, sample: list[float]) -> float | None:
    if len(sample) < 2:
        return None
    mu = mean(sample)
    sigma = pstdev(sample)
    if sigma == 0:
        return 0.0
    return (value - mu) / sigma


def location_tag(snap: Any, price: Decimal | None, cfg: Any = None) -> str | None:
    """Prioritize events near swing H/L, S/R, VWAP, HVN, consolidation extremes."""

    if price is None or price <= 0:
        return None
    atr = optional_decimal(get(snap, "atr", None)) or Decimal("0")
    mult = Decimal(str(cfg_get(cfg, "liquidation", "location_atr_mult", default=1.0)))
    band = atr * mult if atr > 0 else price * Decimal("0.003")

    checks = (
        ("swing_low", get(snap, "last_swing_low", get(snap, "swing_low", None))),
        ("swing_high", get(snap, "last_swing_high", get(snap, "swing_high", None))),
        ("support", get(snap, "support", None)),
        ("resistance", get(snap, "resistance", None)),
        ("vwap", get(snap, "vwap", None)),
        ("hvn", get(snap, "hvn", None)),
        ("consolidation_low", get(snap, "consolidation_low", None)),
        ("consolidation_high", get(snap, "consolidation_high", None)),
    )
    hits: list[str] = []
    for name, raw in checks:
        level = optional_decimal(raw)
        if level is None:
            continue
        if abs(price - level) <= band:
            hits.append(name)
    if hits:
        return "+".join(hits)
    explicit = get(snap, "liq_location", None)
    return str(explicit) if explicit else None


def evaluate_liquidation(
    snap: Any,
    *,
    side: str,
    history: Iterable[LiquidationEvent] | Iterable[dict[str, Any]] | None = None,
    cfg: Any = None,
    now_ms: int | None = None,
) -> LiquidationFields:
    """Adaptive significant-event + location + reaction. Never treats missing as 0."""

    v2 = cfg if isinstance(cfg, dict) and "liquidation" in cfg else load_v2_config()
    liq_cfg = v2.get("liquidation", {}) if isinstance(v2, dict) else {}
    missing_as_zero = bool(get(snap, "liq_missing_as_zero", False))
    if missing_as_zero:
        return empty_liquidation(missing=("liq_missing_treated_as_zero",))

    events = list(history or get(snap, "liquidation_history", ()) or ())
    current = _current_event(snap)
    has_snapshot_metrics = (
        optional_decimal(get(snap, "liq_notional", None)) is not None
        or get(snap, "liq_percentile", None) is not None
        or get(snap, "liq_significant", None) is not None
    )
    if current is None and not events and not has_snapshot_metrics:
        return empty_liquidation(missing=("liquidation",))

    notionals = [_event_notional(item) for item in events]
    notionals = [item for item in notionals if item is not None]
    lookback = int(liq_cfg.get("lookback_events", 200))
    min_n = int(liq_cfg.get("min_lookback_events", 30))
    sample = [float(item) for item in notionals[-lookback:]]

    notional = optional_decimal(get(snap, "liq_notional", None))
    if notional is None and current is not None:
        notional = _event_notional(current)
    if notional is None:
        return empty_liquidation(missing=("liq_notional",))

    if len(sample) < min_n and get(snap, "liq_percentile", None) is None:
        return empty_liquidation(missing=("liq_rolling_history",))

    sample_for_stats = sample + ([float(notional)] if sample else [])
    percentile = optional_float(get(snap, "liq_percentile", None))
    if percentile is None:
        percentile = percentile_rank(float(notional), sample) if sample else None
    z = optional_float(get(snap, "liq_z_score", None))
    if z is None:
        z = z_score(float(notional), sample_for_stats)

    oi = optional_decimal(get(snap, "oi", get(snap, "open_interest", None)))
    volume = optional_decimal(get(snap, "volume", get(snap, "bar_volume", None)))
    vs_oi = float(notional / oi) if oi is not None and oi > 0 else optional_float(get(snap, "liq_vs_oi", None))
    vs_vol = (
        float(notional / volume)
        if volume is not None and volume > 0
        else optional_float(get(snap, "liq_vs_volume", None))
    )

    threshold = float(liq_cfg.get("significant_percentile", 95.0))
    z_min = float(liq_cfg.get("z_score_min", 1.65))
    significant = bool(
        (percentile is not None and percentile >= threshold) or (z is not None and z >= z_min)
    )
    if get(snap, "liq_significant", None) is not None:
        significant = bool(get(snap, "liq_significant"))

    liq_side = classify_liq_side(str(get(snap, "liq_side", get(snap, "liquidation_side", "")) or ""))
    if liq_side is None and current is not None:
        liq_side = classify_liq_side(str(get(current, "side", "")))

    price = optional_decimal(get(snap, "liq_price", get(snap, "price", None)))
    location = location_tag(snap, price, v2)
    if get(snap, "liq_location", None):
        location = str(get(snap, "liq_location"))

    stale_ms = int(liq_cfg.get("stale_ms", 14_400_000))
    ts = optional_int(get(snap, "liq_ts", get(snap, "liq_timestamp_ms", None)))
    clock = now_ms if now_ms is not None else optional_int(get(snap, "timestamp", get(snap, "ts_ms", None)))
    if ts is not None and clock is not None and clock - ts > stale_ms:
        return LiquidationFields(
            side=liq_side,
            notional=notional,
            percentile=percentile,
            z_score=z,
            vs_oi=vs_oi,
            vs_volume=vs_vol,
            location=location,
            reaction=None,
            significant=significant,
            flip=False,
            missing=("liq_stale",),
            timestamp_ms=ts,
        )

    reaction = _reaction(snap, side)
    want_long_liq = side.lower() == "long"
    side_ok = (liq_side == "long") if want_long_liq else (liq_side == "short")
    require_location = bool(liq_cfg.get("require_location", True))
    require_reaction = bool(liq_cfg.get("require_reaction", True))
    location_ok = bool(location) if require_location else True
    reaction_ok = reaction is not None if require_reaction else True
    flip = bool(significant and side_ok and location_ok and reaction_ok)
    if get(snap, "liquidation_flip", None) is not None:
        flip = bool(get(snap, "liquidation_flip")) and significant and side_ok and reaction_ok and location_ok

    missing: list[str] = []
    if not side_ok:
        missing.append("liq_side_mismatch")
    if require_location and not location:
        missing.append("liq_location")
    if require_reaction and reaction is None:
        missing.append("liq_reaction")

    return LiquidationFields(
        side=liq_side,
        notional=notional,
        percentile=percentile,
        z_score=z,
        vs_oi=vs_oi,
        vs_volume=vs_vol,
        location=location,
        reaction=reaction,
        significant=significant,
        flip=flip,
        missing=tuple(missing),
        timestamp_ms=ts,
    )


def liquidation_alone_is_not_enough(fields: LiquidationFields) -> bool:
    """True when magnitude is present but flip is incomplete (constitution)."""

    return bool(fields.significant) and not fields.flip


def _reaction(snap: Any, side: str) -> str | None:
    if side.lower() == "long":
        if bool(get(snap, "absorption_reclaim", get(snap, "reclaim", False))):
            return "absorption_reclaim"
        return None
    if bool(get(snap, "exhaustion_rejection", get(snap, "rejection", False))):
        return "exhaustion_rejection"
    return None


def _current_event(snap: Any) -> Any | None:
    raw = get(snap, "liquidation", get(snap, "latest_liquidation", None))
    return raw


def _event_notional(event: Any) -> Decimal | None:
    if event is None:
        return None
    if isinstance(event, LiquidationEvent):
        return event.price * event.size
    explicit = optional_decimal(get(event, "notional", get(event, "liq_notional", None)))
    if explicit is not None:
        return explicit
    price = optional_decimal(get(event, "price", None))
    size = optional_decimal(get(event, "size", None))
    if price is None or size is None:
        return None
    return price * size


def forward_horizon_returns(
    closes: list[float],
    event_index: int,
    horizons: Iterable[int],
) -> dict[str, float | None]:
    """Forward close-to-close moves after a liquidation bar. None if truncated."""

    out: dict[str, float | None] = {}
    if event_index < 0 or event_index >= len(closes) or closes[event_index] == 0:
        return {f"h{h}": None for h in horizons}
    base = closes[event_index]
    for horizon in horizons:
        target = event_index + horizon
        if target >= len(closes):
            out[f"h{horizon}"] = None
        else:
            out[f"h{horizon}"] = (closes[target] / base) - 1.0
    return out


def is_finite(value: float | None) -> bool:
    return value is not None and math.isfinite(value)


def event_market(event: Any) -> str:
    return normalize_asset(get(event, "market", get(event, "asset", "")))
