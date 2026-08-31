"""Tests for offline range-sweep research."""
from __future__ import annotations

from decimal import Decimal

from src.exchange.market_data import Candle
from src.research.range_sweep import (
    FIVE_MIN_MS,
    CandidateTrade,
    RangeSweepConfig,
    detect_ranges,
    generate_candidate_trades,
    summarize_result,
)


def test_detect_ranges_requires_touches_width_and_market_build() -> None:
    candles = [*_range_window(), _candle(8, "100", high="104", low="96"), _candle(9, "101", high="105", low="97")]
    ranges = detect_ranges(candles, config=_test_config())

    assert len(ranges) == 1
    detected = ranges[0]
    assert detected.range_high == Decimal("110")
    assert detected.range_low == Decimal("90")
    assert detected.range_mid == Decimal("100")
    assert detected.touch_count_high >= 2
    assert detected.touch_count_low >= 2
    assert detected.volume_build is True


def test_generate_candidate_trades_long_sweep_closes_back_inside() -> None:
    candles = [
        *_range_window(),
        _candle(8, "95", open_="99", high="100", low="88"),
        _candle(9, "111", open_="96", high="111", low="94"),
    ]
    ranges = detect_ranges(candles, config=_test_config())
    trades = generate_candidate_trades(candles, ranges, config=_test_config())

    assert len(trades) == 1
    trade = trades[0]
    assert trade.side == "long"
    assert trade.entry_ts_ms == 9 * FIVE_MIN_MS
    assert trade.entry_price == Decimal("95")
    assert trade.tp1 == Decimal("100")
    assert trade.tp2 == Decimal("110")
    assert trade.exit_reason == "tp2"
    assert trade.r_multiple > 0


def test_summarize_result_requires_real_sample_before_paper_promotion() -> None:
    result = summarize_result(
        "HYPE",
        _range_window(),
        [],
        [
            CandidateTrade(
                range_id=1,
                side="long",
                entry_index=8,
                entry_ts_ms=9 * FIVE_MIN_MS,
                entry_price=Decimal("95"),
                stop_price=Decimal("88"),
                tp1=Decimal("100"),
                tp2=Decimal("110"),
                exit_ts_ms=10 * FIVE_MIN_MS,
                exit_price=Decimal("110"),
                exit_reason="tp2",
                r_multiple=1.0,
                btc_regime="UNKNOWN",
            )
        ],
    )

    assert result.long_stats.trade_count == 1
    assert result.total_stats.profit_factor == float("inf")
    assert result.worth_promoting_to_paper is False
    assert "fewer than 20" in result.promotion_detail


def _test_config() -> RangeSweepConfig:
    return RangeSweepConfig(
        lookback_bars=8,
        min_bars_inside=8,
        min_inside_ratio=0.80,
        atr_period=3,
        atr_stop_multiple=Decimal("0.50"),
        max_trade_horizon_bars=4,
    )


def _range_window() -> list[Candle]:
    return [
        _candle(0, "106", high="110", low="97", volume="100"),
        _candle(1, "94", high="103", low="90", volume="100"),
        _candle(2, "101", high="106", low="96", volume="100"),
        _candle(3, "105", high="110", low="98", volume="100"),
        _candle(4, "95", high="104", low="90", volume="150"),
        _candle(5, "100", high="106", low="94", volume="150"),
        _candle(6, "102", high="107", low="95", volume="150"),
        _candle(7, "99", high="105", low="93", volume="150"),
    ]


def _candle(
    index: int,
    close: str,
    *,
    open_: str | None = None,
    high: str,
    low: str,
    volume: str = "100",
) -> Candle:
    return Candle(
        asset="HYPE",
        interval="5m",
        open_ts_ms=index * FIVE_MIN_MS,
        o=Decimal(open_ or close),
        h=Decimal(high),
        l=Decimal(low),
        c=Decimal(close),
        v=Decimal(volume),
    )
