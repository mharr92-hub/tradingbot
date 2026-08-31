"""Mocked tests for the read-only Hyperliquid exchange wrapper."""
from __future__ import annotations

from decimal import Decimal

import pytest

from src.exchange.account import Account
from src.exchange.hl_client import (
    MAINNET_API_URL,
    TESTNET_API_URL,
    HyperliquidClient,
    ReadOnlyExchangeError,
)
from src.exchange.market_data import MarketData, estimate_slippage_bps, top_depth_usd


class FakeInfo:
    """Network-free stand-in for hyperliquid.info.Info."""

    def __init__(self) -> None:
        self.meta_response = {"universe": [{"name": "BTC"}, {"name": "HYPE"}]}
        self.ctxs = [
            {"funding": "0.00001", "openInterest": "10"},
            {"funding": "0.0002", "openInterest": "12345.67"},
        ]
        self.mids = {"BTC": "100000", "HYPE": "10.25"}
        self.book = {
            "coin": "HYPE",
            "time": 1_700_000_000_000,
            "levels": [
                [{"px": "10.20", "sz": "100"}, {"px": "10.10", "sz": "50"}],
                [{"px": "10.30", "sz": "80"}, {"px": "10.40", "sz": "70"}],
            ],
        }
        self.account = {
            "marginSummary": {"accountValue": "1000", "totalMarginUsed": "125"},
            "assetPositions": [
                {
                    "position": {
                        "coin": "HYPE",
                        "szi": "25",
                        "entryPx": "9.5",
                        "positionValue": "250",
                        "unrealizedPnl": "12.5",
                        "liquidationPx": "7.0",
                        "leverage": {"type": "cross", "value": 3},
                    }
                }
            ],
        }
        self.candles = [
            {
                "s": "HYPE",
                "i": "5m",
                "t": 1_700_000_000_000,
                "o": "10",
                "h": "11",
                "l": "9.9",
                "c": "10.5",
                "v": "123.45",
            }
        ]
        self.funding = [
            {
                "time": 1_700_000_000_000,
                "fundingRate": "0.0002",
                "premium": "0.00001",
                "oraclePx": "10.25",
            }
        ]

    def meta(self) -> dict:
        return self.meta_response

    def all_mids(self) -> dict:
        return self.mids

    def l2_snapshot(self, name: str) -> dict:
        assert name == "HYPE"
        return self.book

    def funding_history(self, name: str, startTime: int, endTime: int | None = None) -> list[dict]:
        assert name == "HYPE"
        assert startTime == 1
        assert endTime == 2
        return self.funding

    def user_state(self, address: str) -> dict:
        assert address == "0x0000000000000000000000000000000000000001"
        return self.account

    def candles_snapshot(self, name: str, interval: str, startTime: int, endTime: int) -> list[dict]:
        assert name == "HYPE"
        assert interval == "5m"
        assert startTime == 1
        assert endTime == 2
        return self.candles

    def meta_and_asset_ctxs(self) -> list:
        return [self.meta_response, self.ctxs]


def test_configurable_mainnet_testnet_base_urls() -> None:
    fake = FakeInfo()

    mainnet = HyperliquidClient(mode="mainnet", info_client=fake)
    testnet = HyperliquidClient(mode="testnet", info_client=fake)

    assert mainnet.base_url == MAINNET_API_URL
    assert testnet.base_url == TESTNET_API_URL


def test_client_startup_uses_empty_spot_meta_to_avoid_sdk_spot_index_error(monkeypatch) -> None:
    class SpotMetaSensitiveInfo(FakeInfo):
        def __init__(
            self,
            base_url: str,
            *,
            skip_ws: bool,
            spot_meta: dict | None = None,
        ) -> None:
            if spot_meta is None:
                raise IndexError("list index out of range")
            assert spot_meta == {"universe": [], "tokens": []}
            super().__init__()
            self.base_url = base_url
            self.skip_ws = skip_ws

    monkeypatch.setattr("src.exchange.hl_client.Info", SpotMetaSensitiveInfo)

    client = HyperliquidClient(mode="testnet")

    assert client.base_url == TESTNET_API_URL
    assert client.health().ok


def test_read_only_client_initializes_without_private_key() -> None:
    client = HyperliquidClient(wallet_address=None, api_secret=None, mode="testnet", info_client=FakeInfo())

    assert client.wallet_address is None
    assert client.health().ok
    assert client.is_healthy()


def test_meta_universe_mid_price_and_book() -> None:
    client = HyperliquidClient(mode="testnet", info_client=FakeInfo())
    market_data = MarketData(client)

    assert client.get_universe() == [{"name": "BTC"}, {"name": "HYPE"}]
    assert client.get_mid_price("HYPE") == Decimal("10.25")

    book = market_data.book("HYPE", depth=1)
    assert book.asset == "HYPE"
    assert book.bids[0].price == Decimal("10.20")
    assert book.asks[0].price == Decimal("10.30")
    assert book.mid == Decimal("10.25")
    assert book.spread_bps == Decimal("97.56097560975609756097560976")


def test_market_quality_math_from_l2_depth() -> None:
    client = HyperliquidClient(mode="testnet", info_client=FakeInfo())
    book = MarketData(client).book("HYPE", depth=2)

    assert top_depth_usd(book, side="long") == Decimal("1552.00")
    assert top_depth_usd(book, side="short") == Decimal("1525.00")
    assert estimate_slippage_bps(book, "long", Decimal("1000")) > 0
    assert estimate_slippage_bps(book, "short", Decimal("1200")) > 0
    assert estimate_slippage_bps(book, "long", Decimal("2000")) is None


def test_current_funding_and_open_interest_from_asset_contexts() -> None:
    client = HyperliquidClient(mode="testnet", info_client=FakeInfo())

    assert client.get_funding("HYPE") == Decimal("0.0002")
    assert client.get_open_interest("HYPE") == Decimal("12345.67")


def test_market_data_candles_and_funding_history() -> None:
    client = HyperliquidClient(mode="testnet", info_client=FakeInfo())
    market_data = MarketData(client)

    candles = market_data.candles("HYPE", "5m", 1, 2)
    funding = market_data.funding_history("HYPE", 1, 2)

    assert candles[0].asset == "HYPE"
    assert candles[0].c == Decimal("10.5")
    assert candles[0].v == Decimal("123.45")
    assert funding[0].asset == "HYPE"
    assert funding[0].rate == Decimal("0.0002")
    assert funding[0].premium == Decimal("0.00001")
    assert funding[0].index_price == Decimal("10.25")
    assert funding[0].source == "HL_REST_FUNDING_HISTORY"


def test_missing_wallet_account_methods_return_safe_errors() -> None:
    client = HyperliquidClient(mode="testnet", info_client=FakeInfo())
    account = Account(client)

    state = client.get_account_state()

    assert not state.ok
    assert state.error == "wallet address is required for account reads"
    assert client.get_positions() == []
    assert account.equity() == Decimal("0")
    assert account.positions() == []


def test_account_state_and_positions_are_read_only() -> None:
    address = "0x0000000000000000000000000000000000000001"
    client = HyperliquidClient(wallet_address=address, mode="testnet", info_client=FakeInfo())
    account = Account(client)

    state = client.get_account_state()
    positions = client.get_positions()

    assert state.ok
    assert state.margin_summary["accountValue"] == "1000"
    assert positions[0].asset == "HYPE"
    assert positions[0].side == "long"
    assert positions[0].size == Decimal("25")
    assert account.equity() == Decimal("1000")
    assert account.margin_used() == Decimal("125")
    assert account.free_margin() == Decimal("875")
    assert account.leverage_used("HYPE") == 0.25
    assert account.liquidation_price("HYPE") == Decimal("7.0")


def test_exchange_property_refuses_order_surface() -> None:
    client = HyperliquidClient(mode="testnet", info_client=FakeInfo())

    with pytest.raises(ReadOnlyExchangeError):
        _ = client.exchange
