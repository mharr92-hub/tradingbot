"""X_SIGNAL v0 for ALT_SHORT.

AND gate using existing indicators only. Missing data → no trade (fail closed).
Not the rejected standalone OI-divergence long mean-reversion recipe.
Not a funding-alone entry.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from ...indicators.structure import classify_structure, find_pivots
from ...policy.btc_regime import BtcRegime, classify_btc_regime
from ...policy.quality import market_quality_gate

XSignalKind = Literal["systemic", "idiosyncratic"]
FUNDING_PERCENTILE_HIGH = 70.0
OI_PERCENTILE_ELEVATED = 70.0
RS_BOTTOM_DECILE = 10.0
RVOL_CLIMAX_DEFAULT = 1.75


@dataclass(frozen=True)
class XSignalResult:
    """AND-gate outcome. ``fire`` is False unless every required input PASSES."""

    fire: bool
    kind: XSignalKind | None
    missing_data: tuple[str, ...]
    failed: tuple[str, ...]
    conditions: dict[str, bool | None]
    reasons: tuple[str, ...]


def evaluate_x_signal(snap: Any, cfg: Any = None) -> XSignalResult:
    """Evaluate X_SIGNAL v0. Do not invent RSI-style indicators."""

    missing: list[str] = []
    failed: list[str] = []
    reasons: list[str] = []
    conditions: dict[str, bool | None] = {}

    btc_regime = _btc_regime(snap)
    rs_percentile = _optional_float(_get(snap, "rs_percentile_vs_btc", _get(snap, "rs_percentile", None)))
    systemic = btc_regime is BtcRegime.DOWN
    idiosyncratic = rs_percentile is not None and rs_percentile <= RS_BOTTOM_DECILE
    if btc_regime is BtcRegime.UNKNOWN and rs_percentile is None:
        missing.append("btc_regime_or_rs_percentile")
        conditions["condition_1_systemic_or_idiosyncratic"] = None
    else:
        cond1 = systemic or idiosyncratic
        conditions["condition_1_systemic_or_idiosyncratic"] = cond1
        if not cond1:
            failed.append("condition_1")
        elif systemic:
            reasons.append("x_signal:systemic_btc_down")
        else:
            reasons.append("x_signal:idiosyncratic_rs_weak")

    oi_rising = _optional_bool(_get(snap, "oi_rising", None))
    oi_elevated = _optional_bool(_get(snap, "oi_elevated", None))
    oi_percentile = _optional_float(_get(snap, "oi_percentile", None))
    if oi_rising is None and oi_elevated is None and oi_percentile is None:
        missing.append("oi")
        conditions["condition_2_crowding_oi"] = None
    else:
        crowding = (
            bool(oi_rising)
            or bool(oi_elevated)
            or (oi_percentile is not None and oi_percentile >= OI_PERCENTILE_ELEVATED)
        )
        conditions["condition_2_crowding_oi"] = crowding
        if not crowding:
            failed.append("condition_2")
        else:
            reasons.append("x_signal:oi_crowding")

    funding = _optional_decimal(_get(snap, "funding", _get(snap, "funding_rate", None)))
    funding_percentile = _optional_float(_get(snap, "funding_percentile", None))
    if funding is None and funding_percentile is None:
        missing.append("funding")
        conditions["condition_3_funding_crowding"] = None
    else:
        funding_high = (funding is not None and funding > 0) or (
            funding_percentile is not None and funding_percentile >= FUNDING_PERCENTILE_HIGH
        )
        conditions["condition_3_funding_crowding"] = funding_high
        if not funding_high:
            failed.append("condition_3")
        else:
            reasons.append("x_signal:funding_crowding")

    structure_failed = _failed_1h_structure(snap)
    if structure_failed is None:
        missing.append("failed_1h_structure")
        conditions["condition_4_failed_1h_structure"] = None
    else:
        conditions["condition_4_failed_1h_structure"] = structure_failed
        if not structure_failed:
            failed.append("condition_4")
        else:
            reasons.append("x_signal:failed_1h_structure")
            rvol = _optional_float(_get(snap, "rel_volume", _get(snap, "volume_relative", None)))
            if rvol is not None:
                climax = rvol >= float(_cfg(cfg, "rel_vol_short", RVOL_CLIMAX_DEFAULT))
                conditions["rvol_climax"] = climax
                if climax:
                    reasons.append("x_signal:rvol_climax")

    quality = market_quality_gate(snap, cfg, side="short")
    conditions["condition_5_market_quality"] = quality.allowed
    if quality.missing_fields:
        missing.extend(f"quality:{field}" for field in quality.missing_fields)
    if not quality.allowed:
        failed.append("condition_5")
        reasons.append(f"x_signal:{quality.reason}")
    else:
        reasons.append("x_signal:quality_pass")

    kind: XSignalKind | None = None
    if systemic:
        kind = "systemic"
    elif idiosyncratic:
        kind = "idiosyncratic"

    fire = not missing and not failed and kind is not None
    if missing:
        reasons.extend(f"missing:{item}" for item in missing)
    return XSignalResult(
        fire=fire,
        kind=kind if fire else None,
        missing_data=tuple(dict.fromkeys(missing)),
        failed=tuple(failed),
        conditions=conditions,
        reasons=tuple(reasons),
    )


def _btc_regime(snap: Any) -> BtcRegime:
    explicit = _get(snap, "btc_regime", None)
    if explicit is not None:
        try:
            return BtcRegime(str(explicit))
        except ValueError:
            text = str(explicit).upper()
            if text in {"UP", "BTC_UP"}:
                return BtcRegime.UP
            if text in {"DOWN", "BTC_DOWN"}:
                return BtcRegime.DOWN
            if text in {"CHOP", "BTC_CHOP"}:
                return BtcRegime.CHOP
    return classify_btc_regime(
        _optional_bool(_get(snap, "btc_trend_4h_up", _get(snap, "btc_4h_up", None))),
        _optional_bool(_get(snap, "btc_trend_1h_up", _get(snap, "btc_1h_up", None))),
    )


def _failed_1h_structure(snap: Any) -> bool | None:
    explicit = _get(snap, "failed_1h_structure", _get(snap, "bearish_structure", None))
    if explicit is not None:
        return bool(explicit)
    price = _optional_decimal(_get(snap, "price", _get(snap, "h1_close", None)))
    ema50 = _optional_decimal(_get(snap, "h1_ema50", None))
    if price is not None and ema50 is not None and ema50 > 0:
        if price < ema50:
            return True
        highs = _get(snap, "h1_highs", None)
        lows = _get(snap, "h1_lows", None)
        if isinstance(highs, list) and isinstance(lows, list) and len(highs) >= 9:
            snapshot = classify_structure(find_pivots([_dec(v) for v in highs], [_dec(v) for v in lows]))
            return snapshot.is_bearish_structure
        return False
    return None


def _get(source: Any, key: str, default: Any) -> Any:
    if source is None:
        return default
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _cfg(cfg: Any, key: str, default: Any) -> Any:
    if cfg is None:
        return default
    if isinstance(cfg, dict):
        filters = cfg.get("filters", cfg)
        if isinstance(filters, dict) and key in filters:
            return filters[key]
        return cfg.get(key, default)
    return getattr(cfg, key, default)


def _optional_bool(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _optional_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception:
        return None


def _dec(value: Any) -> Decimal:
    parsed = _optional_decimal(value)
    return parsed if parsed is not None else Decimal("0")
