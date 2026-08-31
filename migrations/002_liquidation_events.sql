-- =============================================================
-- migrations/002_liquidation_events.sql
-- Schema version: 2
-- Append-only liquidation event collection.
-- All timestamps are integer ms epoch UTC.
-- Price/size are TEXT (Decimal serialization) to avoid float drift.
-- =============================================================

CREATE TABLE IF NOT EXISTS liquidation_events (
    liquidation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp_ms   INTEGER NOT NULL,
    price          TEXT    NOT NULL,
    side           TEXT    NOT NULL,
    size           TEXT    NOT NULL,
    market         TEXT    NOT NULL,
    source         TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_liquidation_events_ts ON liquidation_events(timestamp_ms);
CREATE INDEX IF NOT EXISTS idx_liquidation_events_market_ts ON liquidation_events(market, timestamp_ms);
CREATE INDEX IF NOT EXISTS idx_liquidation_events_source_ts ON liquidation_events(source, timestamp_ms);
