"""Shared long continuation stack for BTC_LONG and HYPE_LONG.

Architecture: REGIME → POSITIONING → TRIGGER → RISK
5m/15m squeeze + relative volume are TIMING only, not the alpha source.
"""

from __future__ import annotations

from typing import Any

from ...indicators.regime import Regime
from ...policy.btc_regime import BtcRegime, classify_btc_regime
from ...policy.quality import market_quality_gate
from ...signals.filters import (
    SignalDecision,
    TPLevel,
    anti_parabolic_block,
    confirmation_15m_ok,
    snapshot_json,
    volume_confirmation,
)


def long_continuation_decision(
    snap: Any,
    *,
    asset: str,
    book: str,
    btc_regime: BtcRegime,
    cfg: Any = None,
) -> SignalDecision:
    """Long-only continuation. Flat unless BTC regime is UP."""

    passed: list[str] = []
    reasons: list[str] = [f"book:{book}", "stack:regime_positioning_trigger_risk"]

    if btc_regime is not BtcRegime.UP:
        return _blocked(snap, asset, btc_regime, "btc_regime_not_up", reasons, passed, ["btc_regime_up"], cfg)

    reasons.append("regime:btc_up")
    passed.append("btc_regime_up")
    passed.append("positioning_long")

    price = float(_get(snap, "price", 0) or 0)
    ema20 = float(_get(snap, "h1_ema20", 0) or 0)
    ema50 = float(_get(snap, "h1_ema50", 0) or 0)
    if not (price > ema20 > ema50 > 0):
        return _blocked(
            snap, asset, btc_regime, "trend_filter_failed", reasons, passed, ["trend_filter"], cfg
        )
    reasons.append("trend:price_above_h1_ema20_ema20_gt_ema50")
    passed.append("trend_filter")

    if bool(_get(snap, "bearish_structure", False)) or bool(_get(snap, "is_bearish_structure", False)):
        return _blocked(
            snap, asset, btc_regime, "bearish_structure_blocks_long", reasons, passed, ["structure"], cfg
        )
    passed.append("structure")

    if not confirmation_15m_ok(snap, "long", cfg):
        return _blocked(
            snap, asset, btc_regime, "confirmation_15m_failed", reasons, passed, ["confirmation_15m"], cfg
        )
    reasons.append("confirmation_15m_long")
    passed.append("confirmation_15m")

    if anti_parabolic_block(snap, cfg):
        return _blocked(
            snap, asset, btc_regime, "anti_parabolic_block", reasons, passed, ["anti_parabolic_block"], cfg
        )
    passed.append("anti_parabolic_ok")

    squeeze = bool(_get(snap, "squeeze_released_up", _get(snap, "squeeze_released", False)))
    rvol_ok = volume_confirmation(snap, "long", cfg)
    if not (squeeze or rvol_ok):
        return _blocked(
            snap,
            asset,
            btc_regime,
            "trigger_squeeze_or_rvol_required",
            reasons,
            passed,
            ["timing_trigger"],
            cfg,
        )
    reasons.append("trigger:timing_only")
    if squeeze:
        reasons.append("trigger:squeeze_release_up")
    if rvol_ok:
        reasons.append("trigger:rel_volume")
    passed.append("timing_trigger")

    quality = market_quality_gate(snap, cfg, side="long")
    if not quality.allowed:
        return _blocked(
            snap,
            asset,
            btc_regime,
            quality.reason,
            reasons,
            passed,
            ["market_quality"],
            cfg,
            extra_failed=list(quality.missing_fields or quality.unsafe_fields),
        )
    passed.append("market_quality")

    size_reduction = bool(_get(snap, "macro_risk", _get(snap, "macro_event", False)))
    buyback = float(_get(snap, "buyback_strength", 0) or 0)
    extra = {"signal_type": "long", "book": book, "btc_regime": btc_regime.value, "squeeze_is_alpha": False}
    if buyback > 0:
        extra["buyback_sizing_stub"] = buyback
        reasons.append("buyback:sizing_stub_only")

    return SignalDecision(
        fire=True,
        asset=asset,
        side="long",
        timestamp=int(_get(snap, "timestamp", _get(snap, "ts_ms", 0)) or 0),
        regime=_compat_regime(btc_regime),
        confidence_score=min(100.0, 55.0 + 7.5 * len(passed)),
        reason_codes=tuple(reasons),
        invalidation_reason=None,
        proposed_stop_atr_mult=float(_cfg(cfg, "long_sl_atr_mult", 1.1, section="stops")),
        proposed_tp_plan=_tp_plan(cfg),
        snapshot_json=snapshot_json(snap),
        size_reduction_required=size_reduction,
        rules_passed=tuple(passed),
        rules_failed=(),
        extra=extra,
    )


def resolve_btc_regime(snap: Any) -> BtcRegime:
    """BTC regime from snapshot fields or 1h/4h flags."""

    explicit = _get(snap, "btc_regime", None)
    if explicit is not None:
        try:
            return BtcRegime(str(explicit))
        except ValueError:
            pass
    return classify_btc_regime(
        _get(snap, "btc_trend_4h_up", _get(snap, "btc_4h_up", None)),
        _get(snap, "btc_trend_1h_up", _get(snap, "btc_1h_up", None)),
    )


def _blocked(
    snap: Any,
    asset: str,
    btc_regime: BtcRegime,
    reason: str,
    reasons: list[str],
    passed: list[str],
    failed: list[str],
    cfg: Any,
    extra_failed: list[str] | None = None,
) -> SignalDecision:
    failed_rules = tuple([*failed, *(extra_failed or [])])
    return SignalDecision(
        fire=False,
        asset=asset,
        side=None,
        timestamp=int(_get(snap, "timestamp", _get(snap, "ts_ms", 0)) or 0),
        regime=_compat_regime(btc_regime),
        confidence_score=0.0,
        reason_codes=tuple([*reasons, f"blocked:{reason}"]),
        invalidation_reason=reason,
        proposed_stop_atr_mult=float(_cfg(cfg, "long_sl_atr_mult", 1.1, section="stops")),
        proposed_tp_plan=_tp_plan(cfg),
        snapshot_json=snapshot_json(snap),
        rules_passed=tuple(passed),
        rules_failed=failed_rules,
        extra={"signal_type": "long", "book": asset, "btc_regime": btc_regime.value},
    )


def _compat_regime(btc_regime: BtcRegime) -> str:
    if btc_regime is BtcRegime.UP:
        return Regime.BULL.value
    if btc_regime is BtcRegime.DOWN:
        return Regime.BEAR.value
    return Regime.CHOP.value


def _tp_plan(cfg: Any) -> tuple[TPLevel, ...]:
    raw = _cfg(cfg, "long_tp", None, section="stops")
    default = ((0.8, 0.5), (1.5, 0.35), (2.0, 0.15))
    if raw is None:
        return tuple(TPLevel(r=r, fraction=frac) for r, frac in default)
    levels = []
    for item in raw:
        if isinstance(item, dict):
            levels.append(
                TPLevel(
                    r=float(item.get("R", item.get("r")) or 0),
                    fraction=float(item.get("frac", item.get("fraction")) or 0),
                )
            )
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
