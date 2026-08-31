"""Input-driven regime classifier and persistence service.

This module classifies market context only. It does not create trade signals.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, is_dataclass
from enum import Enum
from typing import Any


class Regime(str, Enum):
    """Regime tiers for later risk and side allowance."""

    STRONG_BULL = "STRONG_BULL"
    BULL = "BULL"
    CHOP = "CHOP"
    BEAR = "BEAR"
    RISK_OFF = "RISK_OFF"
    PARABOLIC = "PARABOLIC"


@dataclass(frozen=True)
class RegimeSnapshot:
    """Point-in-time inputs used by the regime classifier."""

    ts_ms: int
    asset: str = "HYPE"
    structure_score: float = 50.0
    btc_trend_up: bool | None = None
    eth_trend_up: bool | None = None
    btc_trend_1h_up: bool | None = None
    btc_trend_4h_up: bool | None = None
    eth_trend_1h_up: bool | None = None
    eth_trend_4h_up: bool | None = None
    btc_momentum_24h: float = 0.0
    eth_momentum_24h: float = 0.0
    btc_drawdown_24h: float = 0.0
    hype_liq_cluster_usd_1h: float = 0.0
    volatility_relative: float = 1.0
    realized_vol_percentile_5m: float = 0.5
    squeeze_released: bool = False
    bb_width_percentile: float = 0.5
    buyback_strength: float = 0.0
    price: float | None = None
    h1_ema20: float | None = None
    volume_relative: float = 1.0
    oi_rising: bool = False
    price_rising: bool = True
    risk_off: bool = False


@dataclass(frozen=True)
class RegimeInputs:
    """Backward-compatible input bundle used by Step 4 tests."""

    structure_score: float = 50.0
    btc_trend_up: bool | None = None
    eth_trend_up: bool | None = None
    btc_trend_1h_up: bool | None = None
    btc_trend_4h_up: bool | None = None
    eth_trend_1h_up: bool | None = None
    eth_trend_4h_up: bool | None = None
    btc_momentum_24h: float = 0.0
    eth_momentum_24h: float = 0.0
    volatility_relative: float = 1.0
    squeeze_released: bool = False
    bb_width_percentile: float = 0.5
    buyback_strength: float = 0.0
    risk_off: bool = False


@dataclass(frozen=True)
class RegimeResult:
    """Regime decision plus persisted scoring details."""

    ts_ms: int
    asset: str
    regime: Regime
    composite: float
    structure: float
    btc_alignment: float
    vol_expansion: float
    buyback: float
    reason_codes: tuple[str, ...]
    snapshot_json: str


RegimeBreakdown = RegimeResult


class RegimeClassifier:
    """Classifies regime context and optionally persists results to Store."""

    def classify(self, snap: Any, cfg: Any = None) -> RegimeResult:
        return classify(snap, cfg)

    def persist(self, store: Any, result: RegimeResult) -> None:
        """Persist one regime result through Store."""

        store.record_regime_result(result)

    def classify_and_persist(self, snap: Any, store: Any, cfg: Any = None) -> RegimeResult:
        """Classify a snapshot and persist the result."""

        result = self.classify(snap, cfg)
        self.persist(store, result)
        return result


def structure_score(snap: Any, cfg: Any = None) -> float:
    """Return 0-100 structure score from explicit input or structure snapshot."""

    explicit = _get(snap, "structure_score", None)
    if explicit is not None:
        return _clamp(float(explicit))

    score = 50.0
    if bool(_get(snap, "is_bullish_structure", False)):
        score += 30.0
    if bool(_get(snap, "is_bearish_structure", False)):
        score -= 30.0
    if bool(_get(snap, "price_above_ema20", False)):
        score += 10.0
    if bool(_get(snap, "price_above_ema50", False)):
        score += 10.0
    if bool(_get(snap, "price_above_ema200", False)):
        score += 10.0
    return _clamp(score)


def btc_alignment_score(snap: Any, cfg: Any = None) -> float:
    """Return 0-100 BTC/ETH trend alignment score from inputs."""

    btc_1h = _optional_bool(_get(snap, "btc_trend_1h_up", None))
    btc_4h = _optional_bool(_get(snap, "btc_trend_4h_up", None))
    eth_1h = _optional_bool(_get(snap, "eth_trend_1h_up", None))
    eth_4h = _optional_bool(_get(snap, "eth_trend_4h_up", None))

    if any(value is not None for value in (btc_1h, btc_4h, eth_1h, eth_4h)):
        score = 40.0
        score += 10.0 if btc_1h else 0.0
        score += 15.0 if btc_4h else 0.0
        score += 6.0 if eth_1h else 0.0
        score += 9.0 if eth_4h else 0.0
    else:
        btc_trend = _optional_bool(_get(snap, "btc_trend_up", None))
        eth_trend = _optional_bool(_get(snap, "eth_trend_up", None))
        if btc_trend is None and eth_trend is None:
            score = 50.0
        else:
            score = 40.0
            if btc_trend:
                score += 25.0
            if eth_trend:
                score += 15.0

    score += max(-20.0, min(20.0, float(_get(snap, "btc_momentum_24h", 0.0)) * 200.0))
    score += max(-10.0, min(10.0, float(_get(snap, "eth_momentum_24h", 0.0)) * 100.0))
    return _clamp(score)


def vol_expansion_score(snap: Any, cfg: Any = None) -> float:
    """Return 0-100 volatility expansion score from squeeze and relative volatility inputs."""

    relative = float(_get(snap, "volatility_relative", _get(snap, "rel_volume", 1.0)))
    percentile = float(_get(snap, "bb_width_percentile", 0.5))
    squeeze_released = bool(_get(snap, "squeeze_released", _get(snap, "just_released", False)))

    score = 30.0
    score += max(0.0, min(35.0, (relative - 1.0) * 35.0))
    score += max(0.0, min(20.0, (1.0 - percentile) * 20.0))
    if squeeze_released:
        score += 15.0
    return _clamp(score)


def buyback_score(snap: Any, cfg: Any = None) -> float:
    """Return 0-100 buyback score from an explicit normalized input."""

    strength = float(_get(snap, "buyback_strength", _get(snap, "buyback", 0.0)))
    if strength <= 1.0:
        return _clamp(strength * 100.0)
    return _clamp(strength)


def composite_score(
    *,
    structure: float,
    btc_alignment: float,
    vol_expansion: float,
    buyback: float,
) -> float:
    """Return weighted composite: 40/30/20/10."""

    return _clamp(
        (_clamp(structure) * 0.40)
        + (_clamp(btc_alignment) * 0.30)
        + (_clamp(vol_expansion) * 0.20)
        + (_clamp(buyback) * 0.10)
    )


def classify(snap: Any, cfg: Any = None) -> RegimeResult:
    """Classify market context from inputs without producing trade signals."""

    structure = structure_score(snap, cfg)
    btc_alignment = btc_alignment_score(snap, cfg)
    vol_expansion = vol_expansion_score(snap, cfg)
    buyback = buyback_score(snap, cfg)
    composite = composite_score(
        structure=structure,
        btc_alignment=btc_alignment,
        vol_expansion=vol_expansion,
        buyback=buyback,
    )

    reasons: list[str] = [
        f"structure:{structure:.1f}",
        f"btc_eth_alignment:{btc_alignment:.1f}",
        f"vol_expansion:{vol_expansion:.1f}",
        f"buyback:{buyback:.1f}",
    ]

    risk_off_reasons = _risk_off_reasons(snap)
    if risk_off_reasons:
        regime = Regime.RISK_OFF
        reasons.extend(risk_off_reasons)
    else:
        base = _base_regime(composite)
        if _is_parabolic(snap, base):
            regime = Regime.PARABOLIC
            reasons.extend(
                (
                    "base:strong_bull",
                    "price_gt_12pct_above_h1_ema20",
                    "realized_vol_gt_90th_pct",
                    "volume_gt_2x_baseline",
                    "oi_rising_with_price",
                )
            )
        else:
            regime = base
            reasons.append(f"base:{regime.value.lower()}")

    return RegimeResult(
        ts_ms=int(_get(snap, "ts_ms", 0) or 0),
        asset=str(_get(snap, "asset", "HYPE") or "HYPE"),
        regime=regime,
        composite=composite,
        structure=structure,
        btc_alignment=btc_alignment,
        vol_expansion=vol_expansion,
        buyback=buyback,
        reason_codes=tuple(reasons),
        snapshot_json=_snapshot_json(snap),
    )


def _base_regime(composite: float) -> Regime:
    if composite >= 75.0:
        return Regime.STRONG_BULL
    if composite >= 55.0:
        return Regime.BULL
    if composite >= 35.0:
        return Regime.CHOP
    return Regime.BEAR


def _risk_off_reasons(snap: Any) -> list[str]:
    reasons: list[str] = []
    if bool(_get(snap, "risk_off", False)):
        reasons.append("risk_off:manual")
    if float(_get(snap, "btc_drawdown_24h", 0.0) or 0.0) <= -0.05:
        reasons.append("risk_off:btc_drawdown_24h")
    if float(_get(snap, "hype_liq_cluster_usd_1h", 0.0) or 0.0) >= 10_000_000:
        reasons.append("risk_off:hype_liq_cluster_usd_1h")
    return reasons


def _is_parabolic(snap: Any, base_regime: Regime) -> bool:
    price = _get(snap, "price", None)
    ema20 = _get(snap, "h1_ema20", None)
    if price is None or ema20 is None or float(ema20) <= 0:
        return False

    price_extension = (float(price) / float(ema20)) - 1.0
    realized_vol_pct = float(_get(snap, "realized_vol_percentile_5m", 0.0) or 0.0)
    volume_relative = float(_get(snap, "volume_relative", _get(snap, "volatility_relative", 0.0)) or 0.0)
    return (
        base_regime == Regime.STRONG_BULL
        and price_extension > 0.12
        and realized_vol_pct > 0.90
        and volume_relative > 2.0
        and bool(_get(snap, "oi_rising", False))
        and bool(_get(snap, "price_rising", True))
    )


def _snapshot_json(snap: Any) -> str:
    if is_dataclass(snap):
        payload = asdict(snap)
    elif isinstance(snap, dict):
        payload = dict(snap)
    else:
        payload = {
            key: value
            for key, value in vars(snap).items()
            if not key.startswith("_")
        } if hasattr(snap, "__dict__") else {"repr": repr(snap)}
    return json.dumps(payload, sort_keys=True, default=str)


def _get(source: Any, key: str, default: Any) -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _optional_bool(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, float(value)))
