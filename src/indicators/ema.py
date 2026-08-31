"""Exponential Moving Average."""
from __future__ import annotations

from decimal import Decimal

ZERO = Decimal("0")


def ema(values: list[Decimal], period: int) -> list[Decimal]:
    """Return standard EMA values with first sample as the seed."""

    if period <= 0:
        raise ValueError("period must be positive")
    if not values:
        return []

    alpha = Decimal("2") / Decimal(period + 1)
    current = values[0]
    result = [current]
    for value in values[1:]:
        current = (value * alpha) + (current * (Decimal("1") - alpha))
        result.append(current)
    return result


class EMA:
    """Stateful streaming EMA."""

    def __init__(self, period: int) -> None:
        if period <= 0:
            raise ValueError("period must be positive")
        self.period = period
        self._alpha = Decimal("2") / Decimal(period + 1)
        self._value: Decimal | None = None

    def update(self, value: Decimal) -> Decimal:
        """Push one sample and return current EMA."""

        if self._value is None:
            self._value = value
        else:
            self._value = (value * self._alpha) + (self._value * (Decimal("1") - self._alpha))
        return self._value

    @property
    def value(self) -> Decimal:
        """Current EMA without pushing a new sample; 0 before first update."""

        return ZERO if self._value is None else self._value
