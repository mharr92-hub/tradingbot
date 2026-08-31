"""Cold-start REST backfill of HYPE and BTC/ETH regime candles."""
from __future__ import annotations

import time

from ..exchange.market_data import Interval, MarketData
from .btc_eth import fetch_btc_eth_candles
from .store import Store

DEFAULT_HYPE_INTERVALS: tuple[Interval, ...] = ("5m", "15m", "1h", "4h")
HYPE_REST_CANDLE_PAGE_LIMIT = 4000
INTERVAL_MS: dict[Interval, int] = {
    "5m": 5 * 60 * 1000,
    "15m": 15 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "4h": 4 * 60 * 60 * 1000,
}


class Backfiller:
    """Cold-start REST backfill. Idempotent through Store insert helpers."""

    def __init__(self, md: MarketData, store: Store, asset: str) -> None:
        """Hold market_data + store + asset."""
        self.md = md
        self.store = store
        self.asset = asset.upper().removesuffix("-PERP")

    def backfill_candles(self, interval: Interval, days: int) -> int:
        """Fetch last N days of candles for interval. Returns rows inserted (new only)."""
        start_ms, end_ms = _window_ms(days)
        if interval not in INTERVAL_MS:
            raise ValueError(f"unsupported HYPE backfill interval: {interval}")

        inserted = 0
        interval_ms = INTERVAL_MS[interval]
        page_span_ms = interval_ms * (HYPE_REST_CANDLE_PAGE_LIMIT - 1)
        cursor = start_ms
        while cursor <= end_ms:
            page_end = min(end_ms, cursor + page_span_ms)
            inserted += self.store.insert_candles(self.md.candles(self.asset, interval, cursor, page_end))
            cursor = page_end + interval_ms
        return inserted

    def backfill_funding(self, days: int) -> int:
        """Fetch last N days of funding rates."""
        start_ms, end_ms = _window_ms(days)
        points = self.md.funding_history(self.asset, start_ms, end_ms)
        before = self.store.conn.total_changes
        for point in points:
            self.store.insert_funding(point)
        return self.store.conn.total_changes - before

    def backfill_btc_eth(self, days: int) -> int:
        """Cross-asset regime needs BTC/ETH 1h and 4h candles from public REST."""
        start_ms, end_ms = _window_ms(days)
        return self.store.insert_candles(fetch_btc_eth_candles(start_ms, end_ms))

    def run(self, days: int) -> dict[str, int]:
        """Run all backfills. Returns {table: rows_inserted}."""
        counts: dict[str, int] = {}
        for interval in DEFAULT_HYPE_INTERVALS:
            counts[f"{self.asset}_{interval}_candles"] = self.backfill_candles(interval, days)
        counts[f"{self.asset}_funding"] = self.backfill_funding(days)
        counts["btc_eth_candles"] = self.backfill_btc_eth(days)
        return counts


def _window_ms(days: int) -> tuple[int, int]:
    if days <= 0:
        raise ValueError("days must be positive")
    end_ms = int(time.time() * 1000)
    return end_ms - (int(days) * 24 * 60 * 60 * 1000), end_ms
