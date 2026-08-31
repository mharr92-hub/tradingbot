"""Public BTC/ETH candle collection for regime context."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from ..exchange.market_data import Candle, Interval

BINANCE_BASE_URL = "https://api.binance.com"
BINANCE_KLINES_PATH = "/api/v3/klines"
BINANCE_LIMIT = 1000
BTC_ETH_ASSETS = ("BTC", "ETH")
BTC_ETH_INTERVALS: tuple[Interval, ...] = ("1h", "4h")
BINANCE_SYMBOLS = {"BTC": "BTCUSDT", "ETH": "ETHUSDT"}
INTERVAL_MS = {
    "1h": 60 * 60 * 1000,
    "4h": 4 * 60 * 60 * 1000,
}


def fetch_btc_eth_candles(
    start_ms: int,
    end_ms: int,
    *,
    assets: tuple[str, ...] = BTC_ETH_ASSETS,
    intervals: tuple[Interval, ...] = BTC_ETH_INTERVALS,
    client: Any | None = None,
    base_url: str = BINANCE_BASE_URL,
) -> list[Candle]:
    """Fetch BTC/ETH candles from Binance public spot REST."""

    close_client = client is None
    resolved_client = httpx.Client(timeout=15.0) if client is None else client
    try:
        candles: list[Candle] = []
        for asset in assets:
            for interval in intervals:
                candles.extend(
                    fetch_binance_candles(
                        asset,
                        interval,
                        start_ms,
                        end_ms,
                        client=resolved_client,
                        base_url=base_url,
                    )
                )
        return candles
    finally:
        if close_client:
            resolved_client.close()


def fetch_binance_candles(
    asset: str,
    interval: Interval,
    start_ms: int,
    end_ms: int,
    *,
    client: Any | None = None,
    base_url: str = BINANCE_BASE_URL,
) -> list[Candle]:
    """Fetch one asset/interval from Binance klines and normalize to Candle."""

    normalized_asset = _normalize_asset(asset)
    if normalized_asset not in BINANCE_SYMBOLS:
        raise ValueError(f"unsupported BTC/ETH regime asset: {asset}")
    if interval not in INTERVAL_MS:
        raise ValueError(f"unsupported BTC/ETH regime interval: {interval}")
    if end_ms <= start_ms:
        return []

    close_client = client is None
    resolved_client = httpx.Client(timeout=15.0) if client is None else client
    cursor = int(start_ms)
    candles: list[Candle] = []
    try:
        while cursor <= end_ms:
            response = resolved_client.get(
                f"{base_url}{BINANCE_KLINES_PATH}",
                params={
                    "symbol": BINANCE_SYMBOLS[normalized_asset],
                    "interval": interval,
                    "startTime": cursor,
                    "endTime": int(end_ms),
                    "limit": BINANCE_LIMIT,
                },
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, list):
                raise ValueError("Binance kline response must be a list")
            if not payload:
                break

            last_open_ms: int | None = None
            for raw in payload:
                candle = parse_binance_kline(raw, asset=normalized_asset, interval=interval)
                if candle is None:
                    continue
                candles.append(candle)
                last_open_ms = candle.open_ts_ms

            if last_open_ms is None:
                break

            next_cursor = last_open_ms + INTERVAL_MS[interval]
            if next_cursor <= cursor:
                break
            cursor = next_cursor

            if len(payload) < BINANCE_LIMIT:
                break
    finally:
        if close_client:
            resolved_client.close()

    return candles


def parse_binance_kline(raw: Any, *, asset: str, interval: Interval) -> Candle | None:
    """Parse a Binance kline array into the shared Candle model."""

    if not isinstance(raw, list | tuple) or len(raw) < 6:
        return None
    try:
        open_ts_ms = int(raw[0])
    except (TypeError, ValueError):
        return None

    o = _decimal(raw[1])
    h = _decimal(raw[2])
    low = _decimal(raw[3])
    c = _decimal(raw[4])
    v = _decimal(raw[5])
    if any(value is None for value in (o, h, low, c, v)):
        return None
    if min(o, h, low, c) <= 0 or v < 0:
        return None
    return Candle(asset=_normalize_asset(asset), interval=interval, open_ts_ms=open_ts_ms, o=o, h=h, l=low, c=c, v=v)


def _normalize_asset(asset: str) -> str:
    normalized = str(asset).upper()
    if normalized.endswith("-PERP"):
        normalized = normalized.removesuffix("-PERP")
    if normalized.endswith("USDT"):
        normalized = normalized.removesuffix("USDT")
    return normalized


def _decimal(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
