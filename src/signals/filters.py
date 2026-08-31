"""Reusable signal filters and shared signal models."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, is_dataclass
from decimal import Decimal
from typing import Any, Literal

Side = Literal["long", "short"]


@dataclass(frozen=True)
class TPLevel:
    """Proposed take-profit rung expressed in R and fraction."""

    r: float
    fraction: float


@dataclass(frozen=True)
class SignalDecision:
    """Shared signal result. Pure data only; no execution behavior."""

    fire: bool
    asset: str
    side: Side | None
    timestamp: int
    regime: str
    confidence_score: float
    reason_codes: tuple[str, ...]
    invalidation_reason: str | None
    proposed_stop_atr_mult: float
    proposed_tp_plan: tuple[TPLevel, ...]
    snapshot_json: str
    size_reduction_required: bool = False
    crash_short: bool = False
    parabolic_management_mode: bool = False
    rules_passed: tuple[str, ...] = ()
    rules_failed: tuple[str, ...] = ()
    extra: dict[str, Any] | None = None

    @property
    def reason(self) -> str:
        """Backward-compatible compact reason string."""

        return "ok" if self.fire else (self.invalidation_reason or "blocked")


def anti_parabolic_block(snap: Any, cfg: Any = None) -> bool:
    """True when a fresh long entry is too extended."""

    if bool(_get(snap, "parabolic_management_mode", False)):
        return False

    price = _decimal(_get(snap, "price", None))
    ema20 = _decimal(_get(snap, "h1_ema20", None))
    ema50 = _decimal(_get(snap, "h1_ema50", None))
    if price is not None and ema20 is not None and ema20 > 0:
        if (price / ema20) - Decimal("1") > _decimal(_cfg(cfg, "max_pct_above_h1_ema20", "0.08")):
            return True
    if price is not None and ema50 is not None and ema50 > 0:
        if (price / ema50) - Decimal("1") > _decimal(_cfg(cfg, "max_pct_above_h1_ema50", "0.15")):
            return True

    run_pct = _decimal(_get(snap, "run_pct_5m", _get(snap, "parabolic_run_pct_5m", 0)))
    return run_pct > _decimal(_cfg(cfg, "parabolic_max_5m_run_pct", "0.06"))


def parabolic_block_long(snap: Any, cfg: Any = None) -> bool:
    """Backward-compatible alias for anti_parabolic_block."""

    return anti_parabolic_block(snap, cfg)


def macro_size_reduction_flag(snap: Any) -> bool:
    """True when macro/event risk should reduce size by 50% later."""

    return bool(_get(snap, "macro_risk", _get(snap, "macro_event", False)))


def spread_ok(snap: Any, cfg: Any = None) -> bool:
    """True when spread is at or below configured max."""

    spread = _decimal(_get(snap, "spread_bps", None))
    if spread is None:
        return True
    return spread <= _decimal(_cfg(cfg, "spread_bps_max", "5"))


def depth_ok(snap: Any, planned_size: Decimal, cfg: Any = None) -> bool:
    """True when top depth is sufficient for planned size."""

    depth = _decimal(_get(snap, "top5_depth", _get(snap, "depth_top5", None)))
    if depth is None:
        return True
    return depth >= (_decimal(_cfg(cfg, "depth_top5_mult", "5")) * planned_size)


def precheck_ok(snap: Any, cfg: Any = None) -> bool:
    """Spread/slippage precheck adapter."""

    if not spread_ok(snap, cfg):
        return False
    slippage = _decimal(_get(snap, "slippage_est_bps", None))
    if slippage is None:
        return True
    return slippage <= _decimal(_cfg(cfg, "max_slippage_bps", _cfg(cfg, "slippage_est_bps_max", "15")))


def confirmation_15m_ok(snap: Any, side: str, cfg: Any = None) -> bool:
    """True when the locked 15m confirmation layer agrees with the side."""

    confirmation = _confirmation_layer(snap)
    if confirmation is None:
        return False

    rel_vol = _decimal(_get(confirmation, "rel_volume", _get(confirmation, "volume_relative", None)))
    if rel_vol is not None:
        key = "rel_vol_15m_long" if side == "long" else "rel_vol_15m_short"
        fallback = "1.0" if side == "long" else "1.2"
        if rel_vol < _decimal(_cfg(cfg, key, fallback)):
            return False

    close = _decimal(_get(confirmation, "close", _get(confirmation, "c", None)))
    ema = _decimal(_get(confirmation, "ema20", _get(confirmation, "short_ema", None)))
    previous_close = _decimal(_get(confirmation, "previous_close", _get(confirmation, "prev_close", None)))

    if side == "long":
        if bool(_get(confirmation, "rejecting_breakout", _get(confirmation, "rejection", False))):
            return False
        explicit = _get(confirmation, "aligned_up", _get(confirmation, "confirms_breakout", None))
        if explicit is not None:
            return bool(explicit)
        aligned_by_ema = close is not None and ema is not None and close >= ema
        aligned_by_close = close is not None and previous_close is not None and close >= previous_close
        return aligned_by_ema or aligned_by_close

    explicit = _get(confirmation, "aligned_down", _get(confirmation, "confirms_breakdown", None))
    if explicit is not None and not bool(explicit):
        return False
    breakdown_flag = bool(_get(confirmation, "confirms_breakdown", False))
    aligned_by_ema = close is not None and ema is not None and close <= ema
    aligned_by_close = close is not None and previous_close is not None and close <= previous_close
    return breakdown_flag or aligned_by_ema or aligned_by_close


def strict_chop_ok(snap: Any, cfg: Any = None) -> bool:
    """True when CHOP longs are unusually strict/high quality."""

    return (
        bool(_get(snap, "strict_chop_ok", False))
        or (
            bool(_get(snap, "squeeze_released_up", _get(snap, "squeeze_released", False)))
            and volume_confirmation(snap, "long", cfg)
            and oi_confirmation(snap, required=True)
            and precheck_ok(snap, cfg)
        )
    )


def funding_ok(snap: Any, side: str, cfg: Any = None) -> bool:
    """Long: funding <= max. Short: funding >= min."""

    funding = _decimal(_get(snap, "funding", _get(snap, "funding_rate", None)))
    if funding is None:
        return True
    if side == "long":
        return funding <= _decimal(_cfg(cfg, "funding_long_max", "0.0005"))
    return funding >= _decimal(_cfg(cfg, "funding_short_min", "0"))


def oi_confirmation(snap: Any, required: bool = False) -> bool:
    """True when OI is rising if provided, or optional when absent."""

    value = _get(snap, "oi_rising", None)
    if value is None:
        return not required
    return bool(value)


def volume_confirmation(snap: Any, side: str, cfg: Any = None) -> bool:
    """True when relative volume clears the side-specific threshold."""

    rel_vol = _decimal(_get(snap, "rel_volume", _get(snap, "volume_relative", 0)))
    key = "rel_vol_long" if side == "long" else "rel_vol_short"
    default = "1.5" if side == "long" else "2.0"
    return rel_vol >= _decimal(_cfg(cfg, key, default))


def snapshot_json(snap: Any) -> str:
    """Serialize a signal snapshot for journaling."""

    if is_dataclass(snap):
        payload = asdict(snap)
    elif isinstance(snap, dict):
        payload = dict(snap)
    elif hasattr(snap, "__dict__"):
        payload = {key: value for key, value in vars(snap).items() if not key.startswith("_")}
    else:
        payload = {"repr": repr(snap)}
    return json.dumps(payload, sort_keys=True, default=str)


def _confirmation_layer(snap: Any) -> Any | None:
    layer = _get(snap, "confirmation_15m", None)
    if layer is not None:
        return layer
    layer = _get(snap, "m15", None)
    if layer is not None:
        return layer
    if _get(snap, "m15_close", None) is None and _get(snap, "confirmation_up", None) is None:
        return None
    return {
        "close": _get(snap, "m15_close", None),
        "previous_close": _get(snap, "m15_previous_close", None),
        "ema20": _get(snap, "m15_ema20", None),
        "rel_volume": _get(snap, "m15_rel_volume", None),
        "aligned_up": _get(snap, "confirmation_up", None),
        "aligned_down": _get(snap, "confirmation_down", None),
        "rejecting_breakout": _get(snap, "m15_rejecting_breakout", False),
        "confirms_breakdown": _get(snap, "m15_confirms_breakdown", None),
    }


def _get(source: Any, key: str, default: Any) -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _cfg(cfg: Any, key: str, default: Any) -> Any:
    if cfg is None:
        return default
    if isinstance(cfg, dict):
        filters = cfg.get("filters", cfg)
        execution = cfg.get("execution", {})
        if key in filters:
            return filters[key]
        return execution.get(key, default)
    filters = getattr(cfg, "filters", cfg)
    if isinstance(filters, dict) and key in filters:
        return filters[key]
    return getattr(filters, key, getattr(cfg, key, default))


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))
