"""Read-only REST market-data helpers. Streaming lives in src/data/feed.py."""
from __future__ import annotations

import time
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from .hl_client import HyperliquidClient, normalize_asset

Interval = Literal["1m", "5m", "15m", "1h", "4h", "1d"]


@dataclass(frozen=True)
class Candle:
    """OHLCV candle keyed by (asset, interval, open_ts_ms)."""

    asset: str
    interval: Interval
    open_ts_ms: int
    o: Decimal
    h: Decimal
    l: Decimal
    c: Decimal
    v: Decimal


@dataclass(frozen=True)
class FundingPoint:
    """Funding rate sample."""

    asset: str
    ts_ms: int
    rate: Decimal
    premium: Decimal | None = None
    index_price: Decimal | None = None
    source: str = "unknown"
    snapshot_json: str = "{}"


@dataclass(frozen=True)
class BookLevel:
    """One L2 level."""

    price: Decimal
    size: Decimal


@dataclass(frozen=True)
class BookSnapshot:
    """Top-N L2 snapshot."""

    asset: str
    ts_ms: int
    bids: list[BookLevel]
    asks: list[BookLevel]

    @property
    def mid(self) -> Decimal:
        """Midprice = (best_bid + best_ask) / 2."""

        if not self.bids or not self.asks:
            raise ValueError("book snapshot requires at least one bid and ask")
        return (self.bids[0].price + self.asks[0].price) / Decimal("2")

    @property
    def spread_bps(self) -> Decimal:
        """Spread in basis points relative to mid."""

        if not self.bids or not self.asks:
            raise ValueError("book snapshot requires at least one bid and ask")
        return ((self.asks[0].price - self.bids[0].price) / self.mid) * Decimal("10000")


def top_depth_usd(book: BookSnapshot, *, side: str | None = None, levels: int = 5) -> Decimal | None:
    """Return top-N notional depth for the side, or the two-sided minimum."""

    if levels <= 0 or not book.bids or not book.asks:
        return None
    bid_depth = _levels_notional(book.bids[:levels])
    ask_depth = _levels_notional(book.asks[:levels])
    if side == "long":
        return ask_depth
    if side == "short":
        return bid_depth
    return min(bid_depth, ask_depth)


def estimate_slippage_bps(book: BookSnapshot, side: str, notional_usd: Decimal) -> Decimal | None:
    """Estimate market-entry slippage from L2 depth for a quote-notional probe.

    The estimate walks asks for long entries and bids for short entries. It
    returns None when depth cannot fill the requested notional, so callers do
    not accidentally treat missing depth as zero slippage.
    """

    if side not in {"long", "short"} or notional_usd <= 0:
        return None
    levels = book.asks if side == "long" else book.bids
    if not levels:
        return None

    best_price = levels[0].price
    if best_price <= 0:
        return None

    remaining_quote = notional_usd
    filled_base = Decimal("0")
    filled_quote = Decimal("0")
    for level in levels:
        if level.price <= 0 or level.size <= 0:
            continue
        level_quote = level.price * level.size
        take_quote = min(remaining_quote, level_quote)
        if take_quote <= 0:
            continue
        filled_quote += take_quote
        filled_base += take_quote / level.price
        remaining_quote -= take_quote
        if remaining_quote <= 0:
            break

    if remaining_quote > 0 or filled_base <= 0:
        return None

    average_price = filled_quote / filled_base
    if side == "long":
        slippage = ((average_price - best_price) / best_price) * Decimal("10000")
    else:
        slippage = ((best_price - average_price) / best_price) * Decimal("10000")
    return max(slippage, Decimal("0"))


class MarketData:
    """Read-only REST-based historical and snapshot reads."""

    def __init__(self, client: HyperliquidClient) -> None:
        self.client = client

    def meta(self) -> dict[str, Any]:
        """Return Hyperliquid perp metadata."""

        return self.client.get_meta()

    def universe(self) -> list[dict[str, Any]]:
        """Return Hyperliquid perp universe."""

        return self.client.get_universe()

    def mid_price(self, asset: str) -> Decimal:
        """Return current mid price from allMids."""

        return self.client.get_mid_price(asset)

    def candles(self, asset: str, interval: Interval, start_ms: int, end_ms: int) -> list[Candle]:
        """Pull historical OHLCV between [start_ms, end_ms]."""

        raw_candles = self.client.info.candles_snapshot(normalize_asset(asset), interval, start_ms, end_ms)
        candles: list[Candle] = []
        for raw in raw_candles:
            if not isinstance(raw, dict):
                continue
            candle = _parse_candle(raw, fallback_asset=asset, fallback_interval=interval)
            if candle is not None:
                candles.append(candle)
        return candles

    def funding_history(self, asset: str, start_ms: int, end_ms: int) -> list[FundingPoint]:
        """Pull historical funding rates."""

        raw_points = self.client.info.funding_history(normalize_asset(asset), start_ms, end_ms)
        points: list[FundingPoint] = []
        for raw in raw_points:
            if not isinstance(raw, dict):
                continue
            ts_ms = _first_int(raw, ("time", "ts", "timestamp"))
            rate = _first_decimal(raw, ("fundingRate", "funding", "rate"))
            if ts_ms is None or rate is None:
                continue
            points.append(
                FundingPoint(
                    asset=normalize_asset(asset),
                    ts_ms=ts_ms,
                    rate=rate,
                    premium=_first_decimal(raw, ("premium", "premiumRate")),
                    index_price=_first_decimal(raw, ("indexPx", "indexPrice", "oraclePx", "oraclePrice")),
                    source="HL_REST_FUNDING_HISTORY",
                    snapshot_json=json.dumps(raw, sort_keys=True, default=str),
                )
            )
        return points

    def funding(self, asset: str) -> Decimal | None:
        """Return current funding when available."""

        return self.client.get_funding(asset)

    def open_interest(self, asset: str) -> Decimal | None:
        """Return current open interest when available."""

        return self.client.get_open_interest(asset)

    def book(self, asset: str, depth: int = 10) -> BookSnapshot:
        """Return an L2 book snapshot."""

        raw = self.client.get_l2_book(asset)
        parsed = parse_book_snapshot(raw, fallback_asset=asset, depth=depth)
        if parsed is None:
            raise ValueError(f"invalid L2 book snapshot for {asset}")
        return parsed


def parse_book_snapshot(raw: dict[str, Any], *, fallback_asset: str, depth: int = 10) -> BookSnapshot | None:
    """Normalize a raw Hyperliquid l2Book response."""

    asset = normalize_asset(str(raw.get("coin") or raw.get("s") or fallback_asset))
    levels = raw.get("levels")
    if not isinstance(levels, list) or len(levels) < 2:
        return None
    bids = _parse_levels(levels[0])[:depth]
    asks = _parse_levels(levels[1])[:depth]
    if not bids or not asks:
        return None
    ts_ms = _first_int(raw, ("time", "ts", "timestamp")) or int(time.time() * 1000)
    return BookSnapshot(asset=asset, ts_ms=ts_ms, bids=bids, asks=asks)


def _levels_notional(levels: list[BookLevel]) -> Decimal:
    return sum((level.price * level.size for level in levels if level.price > 0 and level.size > 0), Decimal("0"))


def _parse_candle(raw: dict[str, Any], *, fallback_asset: str, fallback_interval: Interval) -> Candle | None:
    ts_ms = _first_int(raw, ("t", "open_ts_ms", "openTime"))
    o = _first_decimal(raw, ("o", "open"))
    h = _first_decimal(raw, ("h", "high"))
    low = _first_decimal(raw, ("l", "low"))
    c = _first_decimal(raw, ("c", "close"))
    v = _first_decimal(raw, ("v", "volume"))
    if any(value is None for value in (ts_ms, o, h, low, c, v)):
        return None
    if min(o, h, low, c) <= 0 or v < 0:
        return None
    interval = raw.get("i") or raw.get("interval") or fallback_interval
    return Candle(
        asset=normalize_asset(str(raw.get("s") or raw.get("coin") or fallback_asset)),
        interval=interval,
        open_ts_ms=ts_ms,
        o=o,
        h=h,
        l=low,
        c=c,
        v=v,
    )


def _parse_levels(raw_levels: Any) -> list[BookLevel]:
    if not isinstance(raw_levels, list):
        return []
    levels: list[BookLevel] = []
    for raw_level in raw_levels:
        if not isinstance(raw_level, dict):
            continue
        price = _first_decimal(raw_level, ("px", "price", "p"))
        size = _first_decimal(raw_level, ("sz", "size", "s"))
        if price is None or size is None or price <= 0 or size < 0:
            continue
        levels.append(BookLevel(price=price, size=size))
    return levels


def _first_decimal(data: dict[str, Any], keys: tuple[str, ...]) -> Decimal | None:
    for key in keys:
        if key in data:
            return _to_decimal(data[key])
    return None


def _first_int(data: dict[str, Any], keys: tuple[str, ...]) -> int | None:
    for key in keys:
        if key not in data:
            continue
        try:
            return int(data[key])
        except (TypeError, ValueError):
            return None
    return None


def _to_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
