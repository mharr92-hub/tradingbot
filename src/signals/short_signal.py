"""Short signal generation. Pure, no I/O and no order placement."""
from __future__ import annotations

from typing import Any

from ..indicators.regime import Regime
from .filters import (
    SignalDecision,
    TPLevel,
    confirmation_15m_ok,
    funding_ok,
    macro_size_reduction_flag,
    precheck_ok,
    snapshot_json,
    volume_confirmation,
)

SHORT_ALLOWED = {Regime.BEAR.value, Regime.RISK_OFF.value}


class ShortSignal:
    """Evaluates strict bearish/risk-off short context."""

    def __init__(self, cfg: Any | None = None) -> None:
        self.cfg = cfg or {}

    def check(self, snap: Any, regime: Regime | str, vol_budget: Any = None) -> SignalDecision:
        """Run short-side rules and return a shared SignalDecision."""

        regime_value = regime.value if isinstance(regime, Regime) else str(regime)
        reasons: list[str] = []
        passed: list[str] = []

        if regime_value not in SHORT_ALLOWED:
            return self._blocked(snap, regime_value, "regime_not_short_allowed", reasons, passed, ["regime_allowed"])
        reasons.append(f"regime:{regime_value.lower()}")
        passed.append("regime_allowed")

        if not bool(_get(snap, "breakdown_5m", _get(snap, "downside_vol_expansion", False))):
            return self._blocked(snap, regime_value, "downside_breakdown_required", reasons, passed, ["downside_breakdown"])
        reasons.append("downside_breakdown")
        passed.append("downside_breakdown")

        price = float(_get(snap, "price", 0) or 0)
        ema50 = float(_get(snap, "h1_ema50", 0) or 0)
        if not (0 < price < ema50):
            return self._blocked(snap, regime_value, "price_below_h1_ema50_required", reasons, passed, ["trend_filter"])
        reasons.append("trend:price_below_h1_ema50")
        passed.append("trend_filter")

        if not bool(_get(snap, "bearish_structure", False)):
            return self._blocked(snap, regime_value, "bearish_structure_required", reasons, passed, ["bearish_structure"])
        reasons.append("bearish_structure")
        passed.append("bearish_structure")

        if not confirmation_15m_ok(snap, "short", self.cfg):
            return self._blocked(snap, regime_value, "confirmation_15m_failed", reasons, passed, ["confirmation_15m"])
        reasons.append("confirmation_15m_short")
        passed.append("confirmation_15m")

        btc_eth_provided = _get(snap, "btc_eth_weak", None)
        if btc_eth_provided is not None and not bool(btc_eth_provided):
            return self._blocked(snap, regime_value, "btc_eth_weakness_required", reasons, passed, ["btc_eth_weakness"])
        if btc_eth_provided is not None:
            reasons.append("btc_eth_weakness")
        passed.append("btc_eth_weakness")

        if not volume_confirmation(snap, "short", self.cfg):
            return self._blocked(snap, regime_value, "volume_confirmation_failed", reasons, passed, ["volume_confirmation"])
        reasons.append("volume_confirmation")
        passed.append("volume_confirmation")

        if not funding_ok(snap, "short", self.cfg):
            return self._blocked(snap, regime_value, "funding_not_short_friendly", reasons, passed, ["funding_ok"])
        passed.append("funding_ok")

        if not precheck_ok(snap, self.cfg):
            return self._blocked(snap, regime_value, "market_precheck_failed", reasons, passed, ["precheck_ok"])
        passed.append("precheck_ok")

        crash_short = self._crash_short_ok(snap, regime_value)
        if crash_short:
            reasons.append("crash_short")

        size_reduction = macro_size_reduction_flag(snap)
        if size_reduction:
            reasons.append("macro_size_reduction_required")

        return SignalDecision(
            fire=True,
            asset=str(_get(snap, "asset", "HYPE")),
            side="short",
            timestamp=int(_get(snap, "timestamp", _get(snap, "ts_ms", 0)) or 0),
            regime=regime_value,
            confidence_score=min(100.0, 55.0 + (len(passed) * 6.5)),
            reason_codes=tuple([*reasons, "no_hero_holding", "fast_tp_plan"]),
            invalidation_reason=None,
            proposed_stop_atr_mult=float(_cfg(self.cfg, "short_sl_atr_mult", 0.9, section="stops")),
            proposed_tp_plan=_tp_plan(self.cfg, "short_tp", ((0.6, 0.7), (1.2, 0.3))),
            snapshot_json=snapshot_json(snap),
            size_reduction_required=size_reduction,
            crash_short=crash_short,
            rules_passed=tuple(passed),
            rules_failed=(),
            extra={"signal_type": "short", "size_expectation": "smaller"},
        )

    def _crash_short_ok(self, snap: Any, regime: str) -> bool:
        return (
            regime == Regime.RISK_OFF.value
            and bool(_get(snap, "liquidation_cluster", False))
            and bool(_get(snap, "fast_breakdown", False))
            and float(_get(snap, "rel_volume", _get(snap, "volume_relative", 0)) or 0) >= 2.0
        )

    def _blocked(
        self,
        snap: Any,
        regime: str,
        reason: str,
        reasons: list[str],
        passed: list[str],
        failed: list[str],
    ) -> SignalDecision:
        return SignalDecision(
            fire=False,
            asset=str(_get(snap, "asset", "HYPE")),
            side=None,
            timestamp=int(_get(snap, "timestamp", _get(snap, "ts_ms", 0)) or 0),
            regime=regime,
            confidence_score=0.0,
            reason_codes=tuple([*reasons, f"blocked:{reason}"]),
            invalidation_reason=reason,
            proposed_stop_atr_mult=float(_cfg(self.cfg, "short_sl_atr_mult", 0.9, section="stops")),
            proposed_tp_plan=_tp_plan(self.cfg, "short_tp", ((0.6, 0.7), (1.2, 0.3))),
            snapshot_json=snapshot_json(snap),
            size_reduction_required=macro_size_reduction_flag(snap),
            rules_passed=tuple(passed),
            rules_failed=tuple(failed),
            extra={"signal_type": "short", "size_expectation": "smaller"},
        )


def _tp_plan(cfg: Any, key: str, default: tuple[tuple[float, float], ...]) -> tuple[TPLevel, ...]:
    raw = _cfg(cfg, key, None, section="stops")
    if raw is None:
        return tuple(TPLevel(r=r, fraction=fraction) for r, fraction in default)
    levels = []
    for item in raw:
        if isinstance(item, dict):
            levels.append(TPLevel(r=float(item.get("R", item.get("r"))), fraction=float(item.get("frac", item.get("fraction")))))
        else:
            levels.append(TPLevel(r=float(item[0]), fraction=float(item[1])))
    return tuple(levels)


def _get(source: Any, key: str, default: Any) -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _cfg(cfg: Any, key: str, default: Any, *, section: str | None = None) -> Any:
    if cfg is None:
        return default
    source = cfg.get(section, cfg) if isinstance(cfg, dict) and section else cfg
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)
