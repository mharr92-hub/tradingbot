"""Volume helpers."""
from __future__ import annotations

from decimal import Decimal
from statistics import median

ZERO = Decimal("0")


def volume_ma(volumes: list[Decimal], period: int) -> list[Decimal]:
    """Return rolling simple average of volume using available history."""

    if period <= 0:
        raise ValueError("period must be positive")
    averages: list[Decimal] = []
    for index in range(len(volumes)):
        window = volumes[max(0, index - period + 1) : index + 1]
        averages.append(sum(window) / Decimal(len(window)) if window else ZERO)
    return averages


def rel_volume(volumes: list[Decimal], lookback: int = 50) -> Decimal:
    """Return latest volume divided by prior rolling median."""

    if lookback <= 0:
        raise ValueError("lookback must be positive")
    if len(volumes) < 2:
        return ZERO

    latest = volumes[-1]
    prior = volumes[max(0, len(volumes) - lookback - 1) : -1]
    if not prior:
        return ZERO

    baseline = Decimal(str(median(prior)))
    if baseline <= 0:
        return ZERO
    if latest <= 0:
        return ZERO
    return latest / baseline
