"""Tests for real BTC/ETH regime context."""
from __future__ import annotations

from decimal import Decimal

from src.backtest.vbt_signals import build_features, regime_snapshot_from_features
from src.data.btc_eth import fetch_btc_eth_candles
from src.exchange.market_data import Candle
from src.indicators.regime import Regime, RegimeSnapshot, btc_alignment_score, classify

FIVE_MIN_MS = 5 * 60 * 1000
ONE_HOUR_MS = 60 * 60 * 1000
FOUR_HOUR_MS = 4 * 60 * 60 * 1000


def test_btc_bullish_alignment_score() -> None:
    score = btc_alignment_score(RegimeSnapshot(ts_ms=1, btc_trend_1h_up=True, btc_trend_4h_up=True))

    assert score > btc_alignment_score(RegimeSnapshot(ts_ms=1, btc_trend_1h_up=False, btc_trend_4h_up=False))


def test_btc_bearish_alignment_score() -> None:
    score = btc_alignment_score(
        RegimeSnapshot(ts_ms=1, btc_trend_1h_up=False, btc_trend_4h_up=False, btc_momentum_24h=-0.04)
    )

    assert score < 40


def test_eth_bullish_alignment_score() -> None:
    score = btc_alignment_score(RegimeSnapshot(ts_ms=1, eth_trend_1h_up=True, eth_trend_4h_up=True))

    assert score > btc_alignment_score(RegimeSnapshot(ts_ms=1, eth_trend_1h_up=False, eth_trend_4h_up=False))


def test_eth_bearish_alignment_score() -> None:
    score = btc_alignment_score(
        RegimeSnapshot(ts_ms=1, eth_trend_1h_up=False, eth_trend_4h_up=False, eth_momentum_24h=-0.04)
    )

    assert score < 40


def test_mixed_btc_eth_conditions_score_between_bull_and_bear() -> None:
    bullish = btc_alignment_score(
        RegimeSnapshot(
            ts_ms=1,
            btc_trend_1h_up=True,
            btc_trend_4h_up=True,
            eth_trend_1h_up=True,
            eth_trend_4h_up=True,
        )
    )
    mixed = btc_alignment_score(
        RegimeSnapshot(
            ts_ms=1,
            btc_trend_1h_up=True,
            btc_trend_4h_up=False,
            eth_trend_1h_up=False,
            eth_trend_4h_up=True,
        )
    )
    bearish = btc_alignment_score(
        RegimeSnapshot(
            ts_ms=1,
            btc_trend_1h_up=False,
            btc_trend_4h_up=False,
            eth_trend_1h_up=False,
            eth_trend_4h_up=False,
        )
    )

    assert bearish < mixed < bullish


def test_regime_score_changes_with_real_btc_eth_state() -> None:
    bullish = classify(
        RegimeSnapshot(
            ts_ms=1,
            structure_score=65,
            btc_trend_1h_up=True,
            btc_trend_4h_up=True,
            eth_trend_1h_up=True,
            eth_trend_4h_up=True,
            volatility_relative=1.0,
            bb_width_percentile=0.5,
        )
    )
    bearish = classify(
        RegimeSnapshot(
            ts_ms=1,
            structure_score=65,
            btc_trend_1h_up=False,
            btc_trend_4h_up=False,
            eth_trend_1h_up=False,
            eth_trend_4h_up=False,
            volatility_relative=1.0,
            bb_width_percentile=0.5,
        )
    )

    assert bullish.btc_alignment > bearish.btc_alignment
    assert bullish.composite > bearish.composite
    assert bullish.regime == Regime.BULL
    assert bearish.regime == Regime.CHOP


def test_build_features_feeds_real_btc_eth_trends_into_regime_snapshot() -> None:
    hype = _candles("HYPE", "5m", 0, FIVE_MIN_MS, _linear(100, 360, Decimal("0.02")))
    btc = [
        *_candles("BTC", "1h", 0, ONE_HOUR_MS, _linear(60_000, 40, Decimal("100"))),
        *_candles("BTC", "4h", 0, FOUR_HOUR_MS, _linear(60_000, 12, Decimal("250"))),
    ]
    eth = [
        *_candles("ETH", "1h", 0, ONE_HOUR_MS, _linear(3_000, 40, Decimal("-5"))),
        *_candles("ETH", "4h", 0, FOUR_HOUR_MS, _linear(3_000, 12, Decimal("-20"))),
    ]

    features = build_features(hype, {}, btc_candles=btc, eth_candles=eth)
    snapshot = regime_snapshot_from_features(features, len(hype) - 1)

    assert features["btc_1h_trend"]["trend_up"][-1] is True
    assert features["btc_4h_trend"]["trend_up"][-1] is True
    assert features["eth_1h_trend"]["trend_up"][-1] is False
    assert features["eth_4h_trend"]["trend_up"][-1] is False
    assert snapshot.btc_trend_1h_up is True
    assert snapshot.btc_trend_4h_up is True
    assert snapshot.eth_trend_1h_up is False
    assert snapshot.eth_trend_4h_up is False


def test_build_features_does_not_use_hype_as_btc_proxy_without_btc_eth_data() -> None:
    hype = _candles("HYPE", "5m", 0, FIVE_MIN_MS, _linear(100, 360, Decimal("0.05")))

    features = build_features(hype, {})
    snapshot = regime_snapshot_from_features(features, len(hype) - 1)

    assert features["cross_asset"]["data_available"][-1] is False
    assert snapshot.btc_trend_1h_up is None
    assert snapshot.btc_trend_4h_up is None
    assert snapshot.eth_trend_1h_up is None
    assert snapshot.eth_trend_4h_up is None
    assert btc_alignment_score(snapshot) == 50.0


def test_fetch_btc_eth_candles_normalizes_binance_klines() -> None:
    class Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> list[list[str | int]]:
            return [[0, "60000", "61000", "59000", "60500", "123.4"]]

    class Client:
        def get(self, url: str, params: dict[str, object]) -> Response:
            assert params["symbol"] == "BTCUSDT"
            assert params["interval"] == "1h"
            return Response()

    candles = fetch_btc_eth_candles(0, ONE_HOUR_MS, assets=("BTC",), intervals=("1h",), client=Client())

    assert candles == [
        Candle(
            asset="BTC",
            interval="1h",
            open_ts_ms=0,
            o=Decimal("60000"),
            h=Decimal("61000"),
            l=Decimal("59000"),
            c=Decimal("60500"),
            v=Decimal("123.4"),
        )
    ]


def _linear(start: int, count: int, step: Decimal) -> list[Decimal]:
    price = Decimal(start)
    values: list[Decimal] = []
    for _ in range(count):
        values.append(price)
        price += step
    return values


def _candles(asset: str, interval: str, start_ms: int, step_ms: int, closes: list[Decimal]) -> list[Candle]:
    return [
        Candle(
            asset=asset,
            interval=interval,
            open_ts_ms=start_ms + index * step_ms,
            o=close,
            h=close + Decimal("1"),
            l=max(Decimal("0.01"), close - Decimal("1")),
            c=close,
            v=Decimal("100"),
        )
        for index, close in enumerate(closes)
    ]
