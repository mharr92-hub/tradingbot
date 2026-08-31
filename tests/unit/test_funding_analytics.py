"""Funding analytics for observation-only paper context."""
from __future__ import annotations

from decimal import Decimal

from src.data.funding_analytics import calculate_funding_analytics
from src.exchange.market_data import FundingPoint


def test_funding_percentile_uses_inclusive_latest_rank() -> None:
    points = [
        FundingPoint("HYPE", 1, Decimal("0.0001")),
        FundingPoint("HYPE", 2, Decimal("0.0002")),
        FundingPoint("HYPE", 3, Decimal("0.0003")),
        FundingPoint("HYPE", 4, Decimal("0.0004")),
    ]

    analytics = calculate_funding_analytics(points[:-1], percentile_lookback_points=3)

    assert analytics.percentile == 100.0
    assert analytics.sample_count == 3


def test_funding_acceleration_is_latest_minus_prior_sample() -> None:
    analytics = calculate_funding_analytics(
        [
            FundingPoint("HYPE", 1, Decimal("0.0001")),
            FundingPoint("HYPE", 2, Decimal("0.0004")),
        ]
    )

    assert analytics.acceleration == Decimal("0.0003")


def test_funding_sign_flip_detects_nonzero_cross() -> None:
    analytics = calculate_funding_analytics(
        [
            FundingPoint("HYPE", 1, Decimal("0.0001")),
            FundingPoint("HYPE", 2, Decimal("-0.0002")),
        ]
    )

    assert analytics.sign_flip is True


def test_funding_sign_flip_ignores_zero_cross() -> None:
    analytics = calculate_funding_analytics(
        [
            FundingPoint("HYPE", 1, Decimal("0")),
            FundingPoint("HYPE", 2, Decimal("-0.0002")),
        ]
    )

    assert analytics.sign_flip is False
