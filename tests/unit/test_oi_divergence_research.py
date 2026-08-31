"""Tests for offline OI divergence research."""
from __future__ import annotations

from decimal import Decimal

from src.data.store import OIPoint
from src.exchange.market_data import Candle, FundingPoint
from src.research.oi_divergence import (
    FIVE_MIN_MS,
    OIDivergenceObservation,
    build_observations,
    classify_oi_divergence,
    summarize_observations,
)


def test_classify_oi_divergence_quadrants() -> None:
    assert classify_oi_divergence(Decimal("1"), Decimal("1")) == "price_up_oi_up"
    assert classify_oi_divergence(Decimal("1"), Decimal("-1")) == "price_up_oi_down"
    assert classify_oi_divergence(Decimal("-1"), Decimal("1")) == "price_down_oi_up"
    assert classify_oi_divergence(Decimal("-1"), Decimal("-1")) == "price_down_oi_down"
    assert classify_oi_divergence(Decimal("0"), Decimal("1")) == "flat_or_zero_delta"


def test_build_observations_labels_forward_returns_without_trading_inputs() -> None:
    candles = _candles([Decimal(100 + index) for index in range(60)])
    oi_points = [
        OIPoint("HYPE", candle.open_ts_ms + FIVE_MIN_MS, Decimal(1_000 + index * 10))
        for index, candle in enumerate(candles)
    ]
    funding_points = [
        FundingPoint("HYPE", candle.open_ts_ms + FIVE_MIN_MS, Decimal("0.0001") + Decimal(index) / 1_000_000)
        for index, candle in enumerate(candles)
    ]

    observations = build_observations(candles, oi_points, funding_points)

    first = observations[0]
    assert len(observations) == 11
    assert first.timestamp_ms == candles[1].open_ts_ms + FIVE_MIN_MS
    assert first.price == Decimal("101")
    assert first.open_interest == Decimal("1010")
    assert first.oi_delta == Decimal("10")
    assert first.classification == "price_up_oi_up"
    assert first.btc_regime == "UNKNOWN"
    assert first.eth_regime == "UNKNOWN"
    assert first.funding == Decimal("0.000101")
    assert first.funding_acceleration == Decimal("0.000001")
    assert first.forward_returns["5m"] == float((Decimal("102") / Decimal("101")) - Decimal("1"))
    assert first.forward_returns["4h"] == float((Decimal("149") / Decimal("101")) - Decimal("1"))


def test_summarize_observations_detects_directional_edge() -> None:
    observations = [
        *_observations("price_up_oi_up", 25, 0.002),
        *_observations("price_up_oi_down", 25, -0.002),
    ]

    result = summarize_observations(observations, min_combo_samples=20)

    assert result.edge_evidence is True
    assert result.classified_sample_count == 50
    assert result.strongest_combinations[0].key == "price up / OI up / BTC BULL / ETH BULL"
    assert result.weakest_combinations[0].key == "price up / OI down / BTC BULL / ETH BULL"


def _candles(closes: list[Decimal]) -> list[Candle]:
    return [
        Candle(
            asset="HYPE",
            interval="5m",
            open_ts_ms=index * FIVE_MIN_MS,
            o=close,
            h=close + Decimal("1"),
            l=close - Decimal("1"),
            c=close,
            v=Decimal("100"),
        )
        for index, close in enumerate(closes)
    ]


def _observations(classification: str, count: int, forward_return: float) -> list[OIDivergenceObservation]:
    return [
        OIDivergenceObservation(
            timestamp_ms=index,
            price=Decimal("100"),
            open_interest=Decimal("1000"),
            oi_delta=Decimal("10"),
            funding=Decimal("0.0001"),
            funding_percentile=50.0,
            funding_acceleration=Decimal("0.0"),
            btc_regime="BULL",
            eth_regime="BULL",
            classification=classification,
            forward_returns={
                "5m": forward_return,
                "15m": forward_return,
                "1h": forward_return,
                "4h": forward_return,
            },
        )
        for index in range(count)
    ]
