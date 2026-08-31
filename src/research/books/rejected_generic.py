"""Isolate the historical HYPE 5m vol-breakout path as REJECTED_GENERIC.

This is the existing ``LongSignal`` / ``ShortSignal`` combo that historically
printed PF ~0.31 on generic range-sweep / symmetric-breakout behavior. It is
NOT the research default and must not be promoted to live.
"""

from __future__ import annotations

from typing import Any

from ...policy.permissions import BookId
from ...signals.long_signal import LongSignal
from ...signals.short_signal import ShortSignal

BOOK = BookId.REJECTED_GENERIC
STATUS = "REJECTED_GENERIC"
HISTORICAL_NOTE = (
    "Existing HYPE 5m squeeze/vol-breakout path. Isolated after generic range-sweep "
    "PF ~0.31 and failed promotion. Research path is BTC_LONG / HYPE_LONG / ALT_SHORT."
)


def check_rejected_generic(snap: Any, regime: Any, cfg: Any = None) -> tuple[Any, Any]:
    """Evaluate the old long/short recipes for historical comparison only."""

    return LongSignal(cfg).check(snap, regime), ShortSignal(cfg).check(snap, regime)
