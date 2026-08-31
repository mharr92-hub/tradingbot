"""Integration tests for the read-only market data feed."""
from __future__ import annotations

import logging
from decimal import Decimal

import pytest

from src.data.feed import FeedConfig, WSFeed
from src.data.store import Store


def _trade(ts_ms: int, price: str, size: str = "1", trade_id: int | None = None) -> dict:
    payload = {
        "coin": "HYPE",
        "time": ts_ms,
        "px": price,
        "sz": size,
        "side": "B",
    }
    if trade_id is not None:
        payload["tid"] = trade_id
    return payload


def test_feed_config_loads(monkeypatch) -> None:
    monkeypatch.setenv("HL_MODE", "testnet")
    monkeypatch.setenv("HL_ASSET", "HYPE")

    config = FeedConfig.from_env()

    assert config.asset == "HYPE"
    assert config.mode == "testnet"
    assert config.url == "wss://api.hyperliquid-testnet.xyz/ws"
    assert config.aggregate_intervals == ("5m", "15m", "1h", "4h")


def test_subscription_payloads_are_read_only(tmp_path) -> None:
    with Store(tmp_path / "hype.db") as store:
        feed = WSFeed(None, store, config=FeedConfig(mode="testnet"))
        payloads = feed.subscription_payloads(["trades", "l2Book", "activeAssetCtx", "allMids"])

    subscriptions = [payload["subscription"] for payload in payloads]
    assert {"type": "trades", "coin": "HYPE"} in subscriptions
    assert {"type": "l2Book", "coin": "HYPE"} in subscriptions
    assert {"type": "activeAssetCtx", "coin": "HYPE"} in subscriptions
    assert {"type": "allMids"} in subscriptions
    assert all(subscription["type"] not in {"orderUpdates", "userEvents", "userFills"} for subscription in subscriptions)


def test_native_candle_subscription_payload_is_read_only(tmp_path) -> None:
    with Store(tmp_path / "hype.db") as store:
        feed = WSFeed(
            None,
            store,
            config=FeedConfig(mode="testnet", native_candle_intervals=("5m",)),
        )
        payloads = feed.subscription_payloads(["candle"])

    assert payloads == [
        {"method": "subscribe", "subscription": {"type": "candle", "coin": "HYPE", "interval": "5m"}}
    ]


def test_candle_aggregation_from_sample_trades(tmp_path) -> None:
    with Store(tmp_path / "hype.db") as store:
        feed = WSFeed(None, store, config=FeedConfig(mode="testnet", trade_gap_threshold_ms=10_000_000))

        assert feed.handle_trade(_trade(0, "10", "1", 1)) == []
        assert feed.handle_trade(_trade(60_000, "11", "2", 2)) == []
        closed = feed.handle_trade(_trade(300_000, "12", "3", 3))

        rows = store.query_candles("HYPE", "5m", 0, 0)

    assert len(closed) == 1
    assert rows[0].o == Decimal("10")
    assert rows[0].h == Decimal("11")
    assert rows[0].l == Decimal("10")
    assert rows[0].c == Decimal("11")
    assert rows[0].v == Decimal("3")


def test_secondary_candles_are_aggregated_and_written(tmp_path) -> None:
    with Store(tmp_path / "hype.db") as store:
        feed = WSFeed(None, store, config=FeedConfig(mode="testnet", trade_gap_threshold_ms=20_000_000))
        feed.handle_trade(_trade(0, "10", "1", 1))
        feed.handle_trade(_trade(900_000, "11", "2", 2))
        feed.handle_trade(_trade(3_600_000, "12", "3", 3))
        feed.handle_trade(_trade(14_400_000, "14", "4", 4))

        fifteen_min = store.query_candles("HYPE", "15m", 0, 0)
        one_hour = store.query_candles("HYPE", "1h", 0, 0)
        four_hour = store.query_candles("HYPE", "4h", 0, 0)

    assert len(fifteen_min) == 1
    assert fifteen_min[0].interval == "15m"
    assert fifteen_min[0].o == Decimal("10")
    assert fifteen_min[0].c == Decimal("10")
    assert fifteen_min[0].v == Decimal("1")
    assert len(one_hour) == 1
    assert one_hour[0].o == Decimal("10")
    assert one_hour[0].h == Decimal("11")
    assert one_hour[0].c == Decimal("11")
    assert one_hour[0].v == Decimal("3")
    assert len(four_hour) == 1
    assert four_hour[0].o == Decimal("10")
    assert four_hour[0].h == Decimal("12")
    assert four_hour[0].c == Decimal("12")
    assert four_hour[0].v == Decimal("6")


def test_duplicate_trade_handling(tmp_path) -> None:
    with Store(tmp_path / "hype.db") as store:
        feed = WSFeed(None, store, config=FeedConfig(mode="testnet"))
        feed.handle_trade(_trade(0, "10", "1", 1))
        feed.handle_trade(_trade(0, "10", "1", 1))
        bucket = feed.aggregator.open_bucket("5m")

    assert feed.duplicate_count == 1
    assert bucket is not None
    assert bucket.v == Decimal("1")


def test_gap_detection(tmp_path) -> None:
    with Store(tmp_path / "hype.db") as store:
        feed = WSFeed(None, store, config=FeedConfig(mode="testnet", trade_gap_threshold_ms=1_000))
        feed.handle_trade(_trade(1_000, "10", "1", 1))
        feed.handle_trade(_trade(3_500, "10.5", "1", 2))

    assert len(feed.gaps) == 1
    assert feed.gaps[0].gap_ms == 2_500


def test_reconnect_state_behavior_mocked(tmp_path) -> None:
    with Store(tmp_path / "hype.db") as store:
        feed = WSFeed(
            None,
            store,
            config=FeedConfig(mode="testnet", reconnect_initial_s=0.5, reconnect_max_s=2.0),
        )
        feed.record_connect()
        assert feed.is_healthy()

        feed.record_disconnect("mock disconnect")
        assert not feed.is_healthy()
        assert feed.reconnect_state.attempts == 1
        assert feed.next_backoff_s() == 0.5

        feed.record_disconnect("mock disconnect again")
        assert feed.reconnect_state.attempts == 2
        assert feed.next_backoff_s() == 1.0


def test_reconnect_log_includes_transport_exception_details(tmp_path, caplog) -> None:
    with Store(tmp_path / "hype.db") as store:
        feed = WSFeed(None, store, config=FeedConfig(mode="testnet"))
        with caplog.at_level(logging.WARNING, logger="src.data.feed"):
            feed.record_disconnect(
                "mock websocket failure",
                exc_type="ConnectionClosedError",
                endpoint="wss://example.invalid/ws",
                channel="websocket",
            )

    assert "Hyperliquid market data feed disconnected" in caplog.text
    assert "endpoint=wss://example.invalid/ws" in caplog.text
    assert "channel=websocket" in caplog.text
    assert "retry_count=1" in caplog.text
    assert "exception_type=ConnectionClosedError" in caplog.text
    assert "message=mock websocket failure" in caplog.text


@pytest.mark.asyncio
async def test_writes_market_snapshots_using_store(tmp_path) -> None:
    with Store(tmp_path / "hype.db") as store:
        feed = WSFeed(None, store, config=FeedConfig(mode="testnet"))
        await feed.handle_message(
            {
                "channel": "activeAssetCtx",
                "data": {
                    "coin": "HYPE",
                    "time": 1_000,
                    "ctx": {
                        "funding": "0.0001",
                        "openInterest": "12345.67",
                        "premium": "0.00001",
                        "oraclePx": "10.25",
                    },
                },
            }
        )
        await feed.handle_message(
            {
                "channel": "l2Book",
                "data": {
                    "coin": "HYPE",
                    "time": 1_000,
                    "levels": [
                        [{"px": "9.90", "sz": "10"}],
                        [{"px": "10.10", "sz": "12"}],
                    ],
                },
            }
        )

        funding = store.read_funding("HYPE", 1_000, 1_000)
        oi = store.read_open_interest("HYPE", 1_000, 1_000)

    assert funding[0].rate == Decimal("0.0001")
    assert funding[0].premium == Decimal("0.00001")
    assert funding[0].index_price == Decimal("10.25")
    assert funding[0].source == "HL_WS_ACTIVE_ASSET_CTX"
    assert '"openInterest": "12345.67"' in funding[0].snapshot_json
    assert oi[0].oi == Decimal("12345.67")
    assert oi[0].source == "HL_WS_ACTIVE_ASSET_CTX"
    assert '"funding": "0.0001"' in oi[0].snapshot_json
    assert feed.last_mid == Decimal("10.00")
