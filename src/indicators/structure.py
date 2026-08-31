"""Market structure: pivots, HH/HL/LH/LL classification."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

PivotKind = Literal["HH", "HL", "LH", "LL"]


@dataclass(frozen=True)
class Pivot:
    """One confirmed pivot. ts_ms is the bar index when no timestamp series is supplied."""

    ts_ms: int
    price: Decimal
    kind: PivotKind


@dataclass(frozen=True)
class StructureSnapshot:
    """Summary of recent structure for the regime classifier."""

    last_pivots: list[Pivot]
    is_bullish_structure: bool
    is_bearish_structure: bool
    last_swing_low: Decimal
    last_swing_high: Decimal


def find_pivots(
    highs: list[Decimal], lows: list[Decimal], left: int = 3, right: int = 3
) -> list[Pivot]:
    """Locate confirmed pivot highs/lows using left/right bar windows."""

    if left <= 0 or right <= 0:
        raise ValueError("left and right must be positive")
    if len(highs) != len(lows) or len(highs) < left + right + 1:
        return []

    pivots: list[Pivot] = []
    previous_high: Decimal | None = None
    previous_low: Decimal | None = None

    for index in range(left, len(highs) - right):
        high_window = highs[index - left : index + right + 1]
        low_window = lows[index - left : index + right + 1]
        high = highs[index]
        low = lows[index]

        is_pivot_high = high == max(high_window) and high_window.count(high) == 1
        is_pivot_low = low == min(low_window) and low_window.count(low) == 1

        if is_pivot_high:
            kind: PivotKind = "HH" if previous_high is None or high > previous_high else "LH"
            pivots.append(Pivot(ts_ms=index, price=high, kind=kind))
            previous_high = high

        if is_pivot_low:
            kind = "HL" if previous_low is None or low > previous_low else "LL"
            pivots.append(Pivot(ts_ms=index, price=low, kind=kind))
            previous_low = low

    return sorted(pivots, key=lambda pivot: pivot.ts_ms)


def classify_structure(pivots: list[Pivot]) -> StructureSnapshot:
    """Classify recent pivots into bullish, bearish, or neutral structure."""

    recent = sorted(pivots, key=lambda pivot: pivot.ts_ms)[-5:]
    highs = [pivot for pivot in recent if pivot.kind in ("HH", "LH")]
    lows = [pivot for pivot in recent if pivot.kind in ("HL", "LL")]

    bullish = bool(highs and lows and highs[-1].kind == "HH" and lows[-1].kind == "HL")
    bearish = bool(highs and lows and highs[-1].kind == "LH" and lows[-1].kind == "LL")

    last_swing_low = lows[-1].price if lows else Decimal("0")
    last_swing_high = highs[-1].price if highs else Decimal("0")
    return StructureSnapshot(
        last_pivots=recent,
        is_bullish_structure=bullish,
        is_bearish_structure=bearish,
        last_swing_low=last_swing_low,
        last_swing_high=last_swing_high,
    )


def structure_score_inputs(
    *,
    price_above_ema20: bool,
    price_above_ema50: bool,
    price_above_ema200: bool,
    snapshot: StructureSnapshot,
) -> float:
    """Simple 1h structure scoring input helper; returns 0-100."""

    score = 0.0
    if price_above_ema20:
        score += 20.0
    if price_above_ema50:
        score += 20.0
    if price_above_ema200:
        score += 20.0
    if snapshot.is_bullish_structure:
        score += 40.0
    elif not snapshot.is_bearish_structure:
        score += 20.0
    return max(0.0, min(100.0, score))
