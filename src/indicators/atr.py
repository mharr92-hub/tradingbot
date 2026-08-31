"""Average True Range using Wilder smoothing."""
from __future__ import annotations

from decimal import Decimal

ZERO = Decimal("0")


def atr(
    highs: list[Decimal], lows: list[Decimal], closes: list[Decimal], period: int = 14
) -> list[Decimal]:
    """Return same-length ATR values; insufficient rows are returned as 0."""

    if period <= 0:
        raise ValueError("period must be positive")
    if not highs or len(highs) != len(lows) or len(highs) != len(closes):
        return [ZERO for _ in highs]

    true_ranges = _true_ranges(highs, lows, closes)
    values = [ZERO for _ in true_ranges]
    if len(true_ranges) < period:
        return values

    current = sum(true_ranges[:period]) / Decimal(period)
    values[period - 1] = current
    for index in range(period, len(true_ranges)):
        current = ((current * Decimal(period - 1)) + true_ranges[index]) / Decimal(period)
        values[index] = current
    return values


class ATR:
    """Stateful streaming ATR for live use."""

    def __init__(self, period: int = 14) -> None:
        if period <= 0:
            raise ValueError("period must be positive")
        self.period = period
        self._previous_close: Decimal | None = None
        self._true_ranges: list[Decimal] = []
        self._value = ZERO

    def update(self, high: Decimal, low: Decimal, close: Decimal) -> Decimal:
        """Push one bar and return current ATR, or 0 while data is insufficient."""

        true_range = _true_range(high, low, self._previous_close)
        self._previous_close = close

        if len(self._true_ranges) < self.period:
            self._true_ranges.append(true_range)
            if len(self._true_ranges) == self.period:
                self._value = sum(self._true_ranges) / Decimal(self.period)
            return self._value

        self._value = ((self._value * Decimal(self.period - 1)) + true_range) / Decimal(self.period)
        return self._value

    @property
    def value(self) -> Decimal:
        """Current ATR without pushing a new bar."""

        return self._value


def _true_ranges(highs: list[Decimal], lows: list[Decimal], closes: list[Decimal]) -> list[Decimal]:
    ranges: list[Decimal] = []
    previous_close: Decimal | None = None
    for high, low, close in zip(highs, lows, closes, strict=True):
        ranges.append(_true_range(high, low, previous_close))
        previous_close = close
    return ranges


def _true_range(high: Decimal, low: Decimal, previous_close: Decimal | None) -> Decimal:
    if previous_close is None:
        return high - low
    return max(high - low, abs(high - previous_close), abs(low - previous_close))
