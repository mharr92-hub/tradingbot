"""Read-only funding analytics for paper snapshots.

Lookbacks are point-count based because Hyperliquid funding samples can be
stored from both REST history and live context updates. The defaults are:

- percentile: last 168 samples, inclusive rank of latest signed rate
- acceleration: latest rate minus the prior stored sample
- sign flip: latest and prior non-zero samples have opposite signs
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

DEFAULT_FUNDING_PERCENTILE_LOOKBACK_POINTS = 168
DEFAULT_FUNDING_ACCELERATION_LOOKBACK_POINTS = 1


@dataclass(frozen=True)
class FundingAnalytics:
    """Computed funding context exposed for observation only."""

    asset: str
    latest_ts_ms: int | None
    latest_rate: Decimal | None
    percentile: float | None
    acceleration: Decimal | None
    sign_flip: bool
    percentile_lookback_points: int
    acceleration_lookback_points: int
    sample_count: int


def calculate_funding_analytics(
    points: list[Any],
    *,
    percentile_lookback_points: int = DEFAULT_FUNDING_PERCENTILE_LOOKBACK_POINTS,
    acceleration_lookback_points: int = DEFAULT_FUNDING_ACCELERATION_LOOKBACK_POINTS,
) -> FundingAnalytics:
    """Calculate funding percentile, acceleration, and sign flip from time-ordered points."""

    if percentile_lookback_points <= 0:
        raise ValueError("percentile_lookback_points must be positive")
    if acceleration_lookback_points <= 0:
        raise ValueError("acceleration_lookback_points must be positive")

    ordered = sorted(points, key=lambda point: int(_get(point, "ts_ms", 0) or 0))
    if not ordered:
        return FundingAnalytics(
            asset="HYPE",
            latest_ts_ms=None,
            latest_rate=None,
            percentile=None,
            acceleration=None,
            sign_flip=False,
            percentile_lookback_points=percentile_lookback_points,
            acceleration_lookback_points=acceleration_lookback_points,
            sample_count=0,
        )

    latest = ordered[-1]
    latest_rate = _decimal(_get(latest, "rate", 0))
    asset = str(_get(latest, "asset", "HYPE") or "HYPE")
    window = ordered[-percentile_lookback_points:]
    window_rates = [_decimal(_get(point, "rate", 0)) for point in window]
    percentile = _inclusive_percentile(latest_rate, window_rates)

    prior_index = len(ordered) - 1 - acceleration_lookback_points
    acceleration = None
    if prior_index >= 0:
        prior_rate = _decimal(_get(ordered[prior_index], "rate", 0))
        acceleration = latest_rate - prior_rate

    sign_flip = False
    if len(ordered) >= 2:
        previous_rate = _decimal(_get(ordered[-2], "rate", 0))
        sign_flip = _sign(previous_rate) != 0 and _sign(latest_rate) != 0 and _sign(previous_rate) != _sign(latest_rate)

    return FundingAnalytics(
        asset=asset,
        latest_ts_ms=int(_get(latest, "ts_ms", 0) or 0),
        latest_rate=latest_rate,
        percentile=percentile,
        acceleration=acceleration,
        sign_flip=sign_flip,
        percentile_lookback_points=percentile_lookback_points,
        acceleration_lookback_points=acceleration_lookback_points,
        sample_count=len(window),
    )


def _inclusive_percentile(latest_rate: Decimal, rates: list[Decimal]) -> float | None:
    if not rates:
        return None
    below_or_equal = sum(1 for rate in rates if rate <= latest_rate)
    return (below_or_equal / len(rates)) * 100.0


def _sign(value: Decimal) -> int:
    if value > 0:
        return 1
    if value < 0:
        return -1
    return 0


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _get(source: Any, key: str, default: Any) -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)
