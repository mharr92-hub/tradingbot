"""Fail-closed market-quality gate.

Missing spread, slippage, or funding → no trade.
Unsafe values → no trade.
This is the research/backtest source of truth. Paper already has a stricter
live-style gate in ``src.cli.run_paper``; both must fail closed.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

REQUIRED_FIELDS = ("spread_bps", "slippage_est_bps", "funding")


@dataclass(frozen=True)
class QualityDecision:
    """Market-quality outcome. ``allowed`` is fail-closed."""

    allowed: bool
    reason: str
    missing_fields: tuple[str, ...]
    unsafe_fields: tuple[str, ...]


def market_quality_gate(snap: Any, cfg: Any = None, *, side: str | None = None) -> QualityDecision:
    """PASS only when spread, slippage, and funding are present and inside bounds."""

    missing = tuple(field for field in REQUIRED_FIELDS if _decimal(_get(snap, field, None)) is None)
    if missing:
        return QualityDecision(False, "MARKET_QUALITY_MISSING", missing, ())

    spread = _decimal(_get(snap, "spread_bps", None))
    slippage = _decimal(_get(snap, "slippage_est_bps", None))
    funding = _decimal(_get(snap, "funding", _get(snap, "funding_rate", None)))
    assert spread is not None and slippage is not None and funding is not None

    max_spread = _cfg_decimal(cfg, "spread_bps_max", "7", section="filters")
    max_slippage = _cfg_decimal(cfg, "max_slippage_bps", "20", section="execution")
    funding_long_max = _cfg_decimal(cfg, "funding_long_max", "0.0007", section="filters")
    funding_short_min = _cfg_decimal(cfg, "funding_short_min", "0", section="filters")

    unsafe: list[str] = []
    if spread > max_spread:
        unsafe.append("spread_bps")
    if slippage > max_slippage:
        unsafe.append("slippage_est_bps")
    resolved_side = str(side or _get(snap, "side", "") or "").lower()
    if resolved_side == "long" and funding > funding_long_max:
        unsafe.append("funding")
    if resolved_side == "short" and funding < funding_short_min:
        unsafe.append("funding")

    if unsafe:
        return QualityDecision(False, "MARKET_QUALITY_UNSAFE", (), tuple(unsafe))
    return QualityDecision(True, "ok", (), ())


def _get(source: Any, key: str, default: Any) -> Any:
    if source is None:
        return default
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _cfg_decimal(cfg: Any, key: str, default: str, *, section: str) -> Decimal:
    if cfg is None:
        return Decimal(default)
    if isinstance(cfg, dict):
        section_value = cfg.get(section, cfg)
        if isinstance(section_value, dict) and key in section_value:
            return Decimal(str(section_value[key]))
        if key in cfg:
            return Decimal(str(cfg[key]))
        return Decimal(default)
    return Decimal(str(getattr(cfg, key, default)))


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception:
        return None
