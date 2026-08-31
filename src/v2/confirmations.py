"""HTF alignment and independent C1/C2 confirmations.

C1 = 15m structure (existing confirmation layer).
C2 = 5m execution (squeeze/rvol/reclaim or reject) — independent information, not a second oscillator.
"""

from __future__ import annotations

from typing import Any

from ..policy.rejection import RejectionReason
from ..signals.filters import confirmation_15m_ok, volume_confirmation
from .util import get, optional_bool, optional_decimal


def htf_alignment(snap: Any, side: str) -> tuple[bool, RejectionReason | None, dict[str, Any]]:
    """4H must not strongly contradict; 1H must agree with the side.

    Missing HTF flags fail closed as DATA_STALE, not as a synthetic pass.
    """

    four = _flag(snap, "trend_4h_up", "h4_up", "btc_trend_4h_up", "btc_4h_up")
    one = _flag(snap, "trend_1h_up", "h1_up", "btc_trend_1h_up", "btc_1h_up")
    if four is None or one is None:
        return False, RejectionReason.NO_TRADE_DATA_STALE, {"regime_4h": four, "trend_1h": one, "missing": True}

    side_key = side.lower()
    if side_key == "long":
        # Strong 4h down contradicts longs. 1h must be bullish.
        if four is False:
            return False, RejectionReason.NO_TRADE_HTF_MISALIGNED, {"regime_4h": "DOWN", "trend_1h": one}
        if one is not True:
            return False, RejectionReason.NO_TRADE_HTF_MISALIGNED, {"regime_4h": "UP_OR_NEUTRAL", "trend_1h": one}
        return True, None, {"regime_4h": "NOT_BEAR", "trend_1h": "BULL"}

    if four is True and _strongly_bullish(snap):
        return False, RejectionReason.NO_TRADE_HTF_MISALIGNED, {"regime_4h": "STRONG_BULL", "trend_1h": one}
    if one is not False:
        return False, RejectionReason.NO_TRADE_HTF_MISALIGNED, {"regime_4h": four, "trend_1h": one}
    return True, None, {"regime_4h": "NOT_STRONG_BULL", "trend_1h": "BEAR"}


def confirmation_1(snap: Any, side: str, cfg: Any = None) -> tuple[bool, str]:
    """15m structure confirmation. Independent of 5m squeeze oscillators."""

    if confirmation_15m_ok(snap, side, cfg):
        return True, "15m_structure"
    return False, "15m_structure"


def confirmation_2(snap: Any, side: str, cfg: Any = None) -> tuple[bool, str]:
    """5m execution trigger: squeeze/rvol/reclaim (long) or reject (short)."""

    side_key = side.lower()
    if side_key == "long":
        reclaim = bool(get(snap, "absorption_reclaim", get(snap, "reclaim", False)))
        squeeze = bool(get(snap, "squeeze_released_up", get(snap, "squeeze_released", False)))
        rvol = volume_confirmation(snap, "long", cfg)
        if reclaim or squeeze or rvol:
            return True, "5m_reclaim_or_squeeze_rvol"
        return False, "5m_reclaim_or_squeeze_rvol"

    reject = bool(get(snap, "exhaustion_rejection", get(snap, "rejection", False)))
    fail_hold = bool(get(snap, "failed_to_hold", get(snap, "failed_1h_structure", False)))
    squeeze = bool(get(snap, "squeeze_into_resistance", get(snap, "short_squeeze", False)))
    rvol = volume_confirmation(snap, "short", cfg)
    if (reject or fail_hold) and (squeeze or rvol or reject):
        return True, "5m_reject_after_squeeze"
    return False, "5m_reject_after_squeeze"


def _flag(snap: Any, *keys: str) -> bool | None:
    for key in keys:
        value = optional_bool(get(snap, key, None))
        if value is not None:
            return value
    return None


def _strongly_bullish(snap: Any) -> bool:
    if bool(get(snap, "explosive_btc_bull", False)):
        return True
    price = optional_decimal(get(snap, "price", None))
    ema20 = optional_decimal(get(snap, "h1_ema20", None))
    if price is None or ema20 is None or ema20 <= 0:
        return False
    return (price / ema20) - 1 >= 0.08
