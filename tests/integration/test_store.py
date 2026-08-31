"""Integration tests for the Phase 1B SQLite store."""
from __future__ import annotations

from decimal import Decimal

from src.data.store import (
    REQUIRED_TABLES,
    SCHEMA_VERSION,
    BotStateRow,
    LiquidationEvent,
    OIPoint,
    Store,
    apply_migrations,
    current_version,
    db_connection,
)
from src.exchange.market_data import Candle, FundingPoint


def test_db_initializes(tmp_path) -> None:
    db_path = tmp_path / "hype.db"

    with Store(db_path) as store:
        health = store.healthcheck()

    assert db_path.exists()
    assert health.ok
    assert health.schema_version == SCHEMA_VERSION


def test_tables_exist(tmp_path) -> None:
    db_path = tmp_path / "hype.db"

    with Store(db_path) as store:
        tables = store.table_names()

    assert tables >= REQUIRED_TABLES


def test_migrations_idempotent(tmp_path) -> None:
    db_path = tmp_path / "hype.db"

    with db_connection(db_path) as conn:
        first = apply_migrations(conn)
        second = apply_migrations(conn)
        version = current_version(conn)

    assert first == SCHEMA_VERSION
    assert second == 0
    assert version == SCHEMA_VERSION


def test_candle_insert_query(tmp_path) -> None:
    db_path = tmp_path / "hype.db"
    candle = Candle(
        asset="HYPE",
        interval="5m",
        open_ts_ms=1_700_000_000_000,
        o=Decimal("10.00"),
        h=Decimal("11.00"),
        l=Decimal("9.50"),
        c=Decimal("10.50"),
        v=Decimal("123.45"),
    )

    with Store(db_path) as store:
        store.insert_candle(candle)
        store.insert_candle(candle)
        rows = store.query_candles("HYPE", "5m", 1_700_000_000_000, 1_700_000_000_000)
        last = store.query_last_candle("HYPE", "5m")

    assert rows == [candle]
    assert last == candle


def test_btc_eth_candles_store_in_shared_candle_table(tmp_path) -> None:
    db_path = tmp_path / "hype.db"
    candles = [
        Candle("BTC", "1h", 1_700_000_000_000, Decimal("60000"), Decimal("61000"), Decimal("59000"), Decimal("60500"), Decimal("10")),
        Candle("ETH", "4h", 1_700_000_000_000, Decimal("3000"), Decimal("3100"), Decimal("2900"), Decimal("3050"), Decimal("100")),
    ]

    with Store(db_path) as store:
        inserted = store.insert_candles(candles)
        btc = store.query_candles("BTC", "1h", 1_700_000_000_000, 1_700_000_000_000)
        eth = store.query_candles("ETH", "4h", 1_700_000_000_000, 1_700_000_000_000)

    assert inserted == 2
    assert btc == [candles[0]]
    assert eth == [candles[1]]


def test_funding_persists_source_premium_index_and_snapshot(tmp_path) -> None:
    db_path = tmp_path / "hype.db"
    point = FundingPoint(
        asset="HYPE",
        ts_ms=1_700_000_000_000,
        rate=Decimal("0.0002"),
        premium=Decimal("0.00001"),
        index_price=Decimal("10.25"),
        source="HL_REST_FUNDING_HISTORY",
        snapshot_json='{"fundingRate":"0.0002"}',
    )

    with Store(db_path) as store:
        store.insert_funding(point)
        rows = store.read_funding("HYPE", 1_700_000_000_000, 1_700_000_000_000)
        latest = store.latest_funding("HYPE")

    assert rows == [point]
    assert latest == point


def test_open_interest_persists_source_and_snapshot(tmp_path) -> None:
    db_path = tmp_path / "hype.db"
    first = OIPoint(
        asset="HYPE",
        ts_ms=1_700_000_000_000,
        oi=Decimal("12345.67"),
        source="HL_WS_ACTIVE_ASSET_CTX",
        snapshot_json='{"openInterest":"12345.67"}',
    )
    second = OIPoint(
        asset="HYPE",
        ts_ms=1_700_000_001_000,
        oi=Decimal("12500.00"),
        source="HL_WS_ACTIVE_ASSET_CTX",
        snapshot_json='{"openInterest":"12500.00"}',
    )

    with Store(db_path) as store:
        store.insert_open_interest(first)
        store.insert_open_interest(second)
        rows = store.read_open_interest("HYPE", 1_700_000_000_000, 1_700_000_001_000)
        latest = store.latest_open_interest("HYPE")
        delta = store.open_interest_delta("HYPE")

    assert rows == [first, second]
    assert latest == second
    assert latest.open_interest == Decimal("12500.00")
    assert delta == Decimal("154.33")


def test_journal_insert(tmp_path) -> None:
    db_path = tmp_path / "hype.db"

    with Store(db_path) as store:
        journal_id = store.insert_journal(
            event="skip",
            reason="test",
            snapshot_json='{"ok": true}',
            ts_ms=1_700_000_000_000,
            boot_id="boot-test",
        )
        rows = list(store.read_journal(1_700_000_000_000, 1_700_000_000_000))

    assert journal_id > 0
    assert len(rows) == 1
    assert rows[0].event == "skip"
    assert rows[0].reason == "test"
    assert rows[0].boot_id == "boot-test"


def test_bot_state_set_get(tmp_path) -> None:
    db_path = tmp_path / "hype.db"
    boot = BotStateRow(ts_ms=1_700_000_000_000, state="BOOT", reason="start", boot_id="boot-test")
    ready = BotStateRow(ts_ms=1_700_000_001_000, state="READY", reason="synced", boot_id="boot-test")

    with Store(db_path) as store:
        store.set_bot_state(boot)
        store.set_bot_state(ready)
        latest = store.get_bot_state()

    assert latest == ready


def test_liquidation_insert_query_and_report(tmp_path) -> None:
    db_path = tmp_path / "hype.db"
    event = LiquidationEvent(
        timestamp_ms=1_700_000_000_000,
        price=Decimal("10.50"),
        side="long",
        size=Decimal("123.45"),
        market="HYPE",
        source="hypedexer",
    )

    with Store(db_path) as store:
        liquidation_id = store.insert_liquidation(event)
        rows = store.read_liquidations(1_700_000_000_000, 1_700_000_000_000)
        report = store.liquidation_collection_report()

    assert liquidation_id > 0
    assert rows == [event]
    assert report.storage_completeness == "complete"
    assert report.row_count == 1
    assert report.estimated_days_collected == 0
    assert report.ready_for_cluster_analysis
    assert report.markets == ("HYPE",)
    assert report.sources == ("hypedexer",)
