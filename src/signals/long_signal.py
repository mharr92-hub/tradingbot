"""Long signal generation. Pure, no I/O and no order placement."""
from __future__ import annotations

from typing import Any

from ..indicators.regime import Regime
from .filters import (
    SignalDecision,
    TPLevel,
    anti_parabolic_block,
    confirmation_15m_ok,
    funding_ok,
    macro_size_reduction_flag,
    oi_confirmation,
    precheck_ok,
    snapshot_json,
    strict_chop_ok,
    volume_confirmation,
)

LONG_ALLOWED = {Regime.STRONG_BULL.value, Regime.BULL.value}


class LongSignal:
    """Evaluates long-entry context. It never places orders."""

    def __init__(self, cfg: Any | None = None) -> None:
        self.cfg = cfg or {}

    def check(self, snap: Any, regime: Regime | str, vol_budget: Any = None) -> SignalDecision:
        """Run long-side rules and return a shared SignalDecision."""

        regime_value = regime.value if isinstance(regime, Regime) else str(regime)
        reasons: list[str] = []
        failed: list[str] = []
        passed: list[str] = []

        if regime_value == Regime.RISK_OFF.value:
            return self._blocked(snap, regime_value, "regime:risk_off", reasons, passed, ["regime_allowed"])

        if regime_value == Regime.CHOP.value:
            if not strict_chop_ok(snap, self.cfg):
                return self._blocked(snap, regime_value, "strict_chop_required", reasons, passed, ["strict_chop_ok"])
            reasons.append("regime:chop_strict")
            passed.append("strict_chop_ok")
        elif regime_value not in LONG_ALLOWED and regime_value != Regime.PARABOLIC.value:
            return self._blocked(snap, regime_value, "regime_not_long_allowed", reasons, passed, ["regime_allowed"])
        else:
            reasons.append(f"regime:{regime_value.lower()}")
            passed.append("regime_allowed")

        if anti_parabolic_block(snap, self.cfg):
            return self._blocked(snap, regime_value, "anti_parabolic_block", reasons, passed, ["anti_parabolic_block"])
        passed.append("anti_parabolic_ok")

        if not bool(_get(snap, "squeeze_released_up", _get(snap, "squeeze_released", False))):
            return self._blocked(snap, regime_value, "squeeze_release_up_required", reasons, passed, ["squeeze_release_up"])
        reasons.append("squeeze_release_up")
        passed.append("squeeze_release_up")

        price = float(_get(snap, "price", 0) or 0)
        ema20 = float(_get(snap, "h1_ema20", 0) or 0)
        ema50 = float(_get(snap, "h1_ema50", 0) or 0)
        if not (price > ema20 > ema50 > 0):
            return self._blocked(snap, regime_value, "trend_filter_failed", reasons, passed, ["trend_filter"])
        reasons.append("trend:price_above_h1_ema20_ema20_gt_ema50")
        passed.append("trend_filter")

        if not confirmation_15m_ok(snap, "long", self.cfg):
            return self._blocked(snap, regime_value, "confirmation_15m_failed", reasons, passed, ["confirmation_15m"])
        reasons.append("confirmation_15m_long")
        passed.append("confirmation_15m")

        if not volume_confirmation(snap, "long", self.cfg):
            return self._blocked(snap, regime_value, "volume_confirmation_failed", reasons, passed, ["volume_confirmation"])
        reasons.append("volume_confirmation")
        passed.append("volume_confirmation")

        if not oi_confirmation(snap, required=bool(_get(snap, "oi_rising_required", False))):
            return self._blocked(snap, regime_value, "oi_confirmation_failed", reasons, passed, ["oi_confirmation"])
        if _get(snap, "oi_rising", None) is not None:
            reasons.append("oi_rising")
        passed.append("oi_confirmation")

        if not funding_ok(snap, "long", self.cfg):
            return self._blocked(snap, regime_value, "funding_too_high", reasons, passed, ["funding_ok"])
        passed.append("funding_ok")

        if not precheck_ok(snap, self.cfg):
            return self._blocked(snap, regime_value, "market_precheck_failed", reasons, passed, ["precheck_ok"])
        passed.append("precheck_ok")

        size_reduction = macro_size_reduction_flag(snap)
        if size_reduction:
            reasons.append("macro_size_reduction_required")

        confidence = _confidence(passed)
        return SignalDecision(
            fire=True,
            asset=str(_get(snap, "asset", "HYPE")),
            side="long",
            timestamp=int(_get(snap, "timestamp", _get(snap, "ts_ms", 0)) or 0),
            regime=regime_value,
            confidence_score=confidence,
            reason_codes=tuple(reasons),
            invalidation_reason=None,
            proposed_stop_atr_mult=float(_cfg(self.cfg, "long_sl_atr_mult", 1.1, section="stops")),
            proposed_tp_plan=_tp_plan(self.cfg, "long_tp", ((0.8, 0.5), (1.5, 0.35), (2.0, 0.15))),
            snapshot_json=snapshot_json(snap),
            size_reduction_required=size_reduction,
            parabolic_management_mode=bool(_get(snap, "parabolic_management_mode", False)),
            rules_passed=tuple(passed),
            rules_failed=(),
            extra={"signal_type": "long"},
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
            proposed_stop_atr_mult=float(_cfg(self.cfg, "long_sl_atr_mult", 1.1, section="stops")),
            proposed_tp_plan=_tp_plan(self.cfg, "long_tp", ((0.8, 0.5), (1.5, 0.35), (2.0, 0.15))),
            snapshot_json=snapshot_json(snap),
            size_reduction_required=macro_size_reduction_flag(snap),
            parabolic_management_mode=bool(_get(snap, "parabolic_management_mode", False)),
            rules_passed=tuple(passed),
            rules_failed=tuple(failed),
            extra={"signal_type": "long"},
        )


def _confidence(passed: list[str]) -> float:
    return min(100.0, 50.0 + (len(passed) * 7.5))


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
