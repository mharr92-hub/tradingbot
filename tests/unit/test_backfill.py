"""Backfill paging behavior."""
from __future__ import annotations

from decimal import Decimal

from src.data.backfill import Backfiller, HYPE_REST_CANDLE_PAGE_LIMIT
from src.data.store import Store
from src.exchange.market_data import Candle


def test_hype_candle_backfill_pages_large_5m_windows(monkeypatch, tmp_path) -> None:
    calls: list[tuple[int, int]] = []

    class FakeMarketData:
        def candles(self, asset: str, interval: str, start_ms: int, end_ms: int) -> list[Candle]:
            calls.append((start_ms, end_ms))
            return [
                Candle(
                    asset=asset,
                    interval=interval,
                    open_ts_ms=start_ms,
                    o=Decimal("10"),
                    h=Decimal("11"),
                    l=Decimal("9"),
                    c=Decimal("10.5"),
                    v=Decimal("1"),
                )
            ]

    monkeypatch.setattr(
        "src.data.backfill._window_ms",
        lambda days: (0, 300_000 * HYPE_REST_CANDLE_PAGE_LIMIT),
    )

    with Store(tmp_path / "hype.db") as store:
        inserted = Backfiller(FakeMarketData(), store, "HYPE").backfill_candles("5m", 180)

    assert inserted == 2
    assert len(calls) == 2
    assert calls[0] == (0, 300_000 * (HYPE_REST_CANDLE_PAGE_LIMIT - 1))
    assert calls[1] == (300_000 * HYPE_REST_CANDLE_PAGE_LIMIT, 300_000 * HYPE_REST_CANDLE_PAGE_LIMIT)
