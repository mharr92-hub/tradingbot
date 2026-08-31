"""Bollinger + Keltner squeeze detector."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .atr import atr
from .ema import ema

ZERO = Decimal("0")


@dataclass(frozen=True)
class SqueezeSnapshot:
    """Current squeeze state on the last bar."""

    in_squeeze: bool
    squeeze_bars: int
    just_released: bool
    released_direction: str
    bb_width: Decimal


def bollinger_bands(
    closes: list[Decimal], period: int = 20, mult: float = 2.0
) -> tuple[list[Decimal], list[Decimal], list[Decimal]]:
    """Return Bollinger Bands as (upper, middle, lower)."""

    if period <= 0:
        raise ValueError("period must be positive")
    multiplier = Decimal(str(mult))
    upper: list[Decimal] = []
    middle: list[Decimal] = []
    lower: list[Decimal] = []
    for index, close in enumerate(closes):
        if index + 1 < period:
            upper.append(close)
            middle.append(close)
            lower.append(close)
            continue
        window = closes[index - period + 1 : index + 1]
        mean = sum(window) / Decimal(period)
        variance = sum((value - mean) ** 2 for value in window) / Decimal(period)
        stddev = variance.sqrt()
        middle.append(mean)
        upper.append(mean + (stddev * multiplier))
        lower.append(mean - (stddev * multiplier))
    return upper, middle, lower


def keltner_channels(
    highs: list[Decimal],
    lows: list[Decimal],
    closes: list[Decimal],
    period: int = 20,
    mult: float = 1.5,
) -> tuple[list[Decimal], list[Decimal], list[Decimal]]:
    """Return Keltner Channels as (upper, middle, lower)."""

    if period <= 0:
        raise ValueError("period must be positive")
    multiplier = Decimal(str(mult))
    middle = ema(closes, period)
    ranges = atr(highs, lows, closes, period)
    upper: list[Decimal] = []
    lower: list[Decimal] = []
    for mid, current_atr in zip(middle, ranges, strict=True):
        upper.append(mid + (current_atr * multiplier))
        lower.append(mid - (current_atr * multiplier))
    return upper, middle, lower


def squeeze_state(
    closes: list[Decimal],
    highs: list[Decimal],
    lows: list[Decimal],
    bb_period: int = 20,
    kc_period: int = 20,
    min_release_bars: int = 6,
) -> SqueezeSnapshot:
    """Compute current squeeze state on the last bar."""

    if not closes or len(closes) != len(highs) or len(closes) != len(lows):
        return SqueezeSnapshot(False, 0, False, "none", ZERO)
    if len(closes) < max(bb_period, kc_period):
        return SqueezeSnapshot(False, 0, False, "none", ZERO)

    bb_upper, bb_middle, bb_lower = bollinger_bands(closes, bb_period)
    kc_upper, _, kc_lower = keltner_channels(highs, lows, closes, kc_period)
    states = [
        bb_upper[index] < kc_upper[index] and bb_lower[index] > kc_lower[index]
        for index in range(len(closes))
    ]

    squeeze_bars = 0
    for in_squeeze in reversed(states):
        if not in_squeeze:
            break
        squeeze_bars += 1

    previous_squeeze_bars = 0
    for in_squeeze in reversed(states[:-1]):
        if not in_squeeze:
            break
        previous_squeeze_bars += 1

    in_squeeze_now = states[-1]
    just_released = (not in_squeeze_now) and previous_squeeze_bars >= min_release_bars
    direction = "none"
    if just_released:
        direction = "up" if closes[-1] >= bb_middle[-1] else "down"

    width = _bb_width(bb_upper[-1], bb_middle[-1], bb_lower[-1])
    return SqueezeSnapshot(
        in_squeeze=in_squeeze_now,
        squeeze_bars=squeeze_bars,
        just_released=just_released,
        released_direction=direction,
        bb_width=width,
    )


def bb_width_percentile(closes: list[Decimal], period: int = 20, lookback: int = 100) -> Decimal:
    """Return the latest Bollinger width percentile over recent widths."""

    if period <= 0 or lookback <= 0:
        raise ValueError("period and lookback must be positive")
    if len(closes) < period:
        return ZERO
    upper, middle, lower = bollinger_bands(closes, period)
    widths = [_bb_width(u, m, l) for u, m, l in zip(upper, middle, lower, strict=True)][period - 1 :]
    if not widths:
        return ZERO
    sample = widths[-lookback:]
    latest = sample[-1]
    less_or_equal = sum(1 for width in sample if width <= latest)
    return Decimal(less_or_equal) / Decimal(len(sample))


def _bb_width(upper: Decimal, middle: Decimal, lower: Decimal) -> Decimal:
    if middle == 0:
        return ZERO
    return (upper - lower) / abs(middle)
