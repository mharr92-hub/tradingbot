"""HTF alignment and confirmations.

Default stack ``htf_1h_exec_15m``: 1h is the trend; 15m is THE TRADE
(C1+C2 collapsed onto ``confirmation_15m_ok`` + 15m structure). 5m is not a gate.

Sibling ``v2_5m``: C1 = 15m structure, C2 = 5m execution (independent of 15m).
"""

from __future__ import annotations

from typing import Any

from ..policy.rejection import RejectionReason
from ..signals.filters import confirmation_15m_ok, volume_confirmation
from .stacks import STACK_HTF_1H_EXEC_15M, STACK_V2_5M, five_m_available, resolve_stack
from .util import get, optional_bool, optional_decimal


def htf_alignment(
    snap: Any,
    side: str,
    *,
    stack: str | None = None,
) -> tuple[bool, RejectionReason | None, dict[str, Any]]:
    """Trend gate. Default stack uses 1h only; ``v2_5m`` also requires 4h not contradict.

    4h BTC regime remains a separate permission-matrix filter. Missing 1h fails closed.
    """

    resolved = resolve_stack(snap, explicit=stack)
    one = _flag(snap, "trend_1h_up", "h1_up", "btc_trend_1h_up", "btc_1h_up")
    if resolved == STACK_HTF_1H_EXEC_15M:
        return _htf_trend_1h(side, one)
    four = _flag(snap, "trend_4h_up", "h4_up", "btc_trend_4h_up", "btc_4h_up")
    if four is None or one is None:
        return False, RejectionReason.NO_TRADE_DATA_STALE, {
            "regime_4h": four,
            "trend_1h": one,
            "missing": True,
            "stack": STACK_V2_5M,
        }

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


def _htf_trend_1h(side: str, one: bool | None) -> tuple[bool, RejectionReason | None, dict[str, Any]]:
    """1h must align. 4h is not a trend gate on the default stack (regime filter only)."""

    meta = {"regime_4h": "FILTER_ONLY", "trend_1h": one, "stack": STACK_HTF_1H_EXEC_15M}
    if one is None:
        return False, RejectionReason.NO_TRADE_DATA_STALE, {**meta, "missing": True}
    side_key = side.lower()
    if side_key == "long":
        if one is not True:
            return False, RejectionReason.NO_TRADE_HTF_MISALIGNED, {**meta, "trend_1h": "NOT_BULL"}
        return True, None, {**meta, "trend_1h": "BULL"}
    if one is not False:
        return False, RejectionReason.NO_TRADE_HTF_MISALIGNED, {**meta, "trend_1h": "NOT_BEAR"}
    return True, None, {**meta, "trend_1h": "BEAR"}


def confirmation_1(snap: Any, side: str, cfg: Any = None) -> tuple[bool, str]:
    """15m structure confirmation. Reused as the default-stack entry trigger."""

    if confirmation_15m_ok(snap, side, cfg):
        return True, "15m_structure"
    return False, "15m_structure"


def confirmation_2(snap: Any, side: str, cfg: Any = None) -> tuple[bool, str]:
    """5m execution trigger for the ``v2_5m`` sibling. Missing 5m fails closed here."""

    if not five_m_available(snap):
        return False, "5m_missing"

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
