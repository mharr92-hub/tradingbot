-- =============================================================
-- migrations/001_initial_schema.sql
-- Schema version: 1
-- All timestamps are integer ms epoch UTC.
-- All prices/sizes are TEXT (Decimal serialization) to avoid float drift.
-- =============================================================

CREATE TABLE IF NOT EXISTS schema_migrations (
    version     INTEGER PRIMARY KEY,
    applied_ts  INTEGER NOT NULL
);

-- Market data --------------------------------------------------

CREATE TABLE IF NOT EXISTS candles (
    asset       TEXT    NOT NULL,
    interval    TEXT    NOT NULL,
    open_ts_ms  INTEGER NOT NULL,
    o           TEXT    NOT NULL,
    h           TEXT    NOT NULL,
    l           TEXT    NOT NULL,
    c           TEXT    NOT NULL,
    v           TEXT    NOT NULL,
    PRIMARY KEY (asset, interval, open_ts_ms)
);
CREATE INDEX IF NOT EXISTS idx_candles_asset_interval_ts ON candles(asset, interval, open_ts_ms);

CREATE TABLE IF NOT EXISTS funding (
    asset   TEXT    NOT NULL,
    ts_ms   INTEGER NOT NULL,
    rate    TEXT    NOT NULL,
    PRIMARY KEY (asset, ts_ms)
);

CREATE TABLE IF NOT EXISTS open_interest (
    asset   TEXT    NOT NULL,
    ts_ms   INTEGER NOT NULL,
    oi      TEXT    NOT NULL,
    PRIMARY KEY (asset, ts_ms)
);

-- Trade lifecycle ----------------------------------------------

CREATE TABLE IF NOT EXISTS trades (
    trade_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    asset           TEXT    NOT NULL,
    side            TEXT    NOT NULL CHECK (side IN ('long', 'short')),
    entry_ts_ms     INTEGER NOT NULL,
    entry_price     TEXT    NOT NULL,
    entry_size      TEXT    NOT NULL,
    entry_cloid     TEXT    NOT NULL,
    stop_price      TEXT    NOT NULL,
    regime          TEXT    NOT NULL,
    risk_pct        REAL    NOT NULL,
    vol_contrib     REAL    NOT NULL,
    snapshot_json   TEXT    NOT NULL,
    exit_ts_ms      INTEGER,
    exit_price      TEXT,
    exit_reason     TEXT,
    realized_pnl    TEXT,
    r_multiple      REAL,
    slippage_bps    REAL,
    fees_paid       TEXT,
    funding_paid    TEXT,
    boot_id         TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_trades_entry_ts ON trades(entry_ts_ms);
CREATE INDEX IF NOT EXISTS idx_trades_exit_ts  ON trades(exit_ts_ms);

CREATE TABLE IF NOT EXISTS positions (
    asset           TEXT    PRIMARY KEY,
    side            TEXT,
    size            TEXT,
    entry_price     TEXT,
    entry_ts_ms     INTEGER,
    current_stop    TEXT,
    stop_oid        INTEGER,
    open_trade_id   INTEGER REFERENCES trades(trade_id),
    last_synced_ms  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    oid             INTEGER PRIMARY KEY,
    cloid           TEXT    NOT NULL UNIQUE,
    asset           TEXT    NOT NULL,
    side            TEXT    NOT NULL,
    kind            TEXT    NOT NULL,
    size            TEXT    NOT NULL,
    price           TEXT,
    trigger_price   TEXT,
    reduce_only     INTEGER NOT NULL,
    status          TEXT    NOT NULL,
    created_ts_ms   INTEGER NOT NULL,
    updated_ts_ms   INTEGER NOT NULL,
    trade_id        INTEGER REFERENCES trades(trade_id)
);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
CREATE INDEX IF NOT EXISTS idx_orders_cloid  ON orders(cloid);

-- Ops / observability ------------------------------------------

CREATE TABLE IF NOT EXISTS journal (
    journal_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms           INTEGER NOT NULL,
    boot_id         TEXT    NOT NULL,
    event           TEXT    NOT NULL,
    side            TEXT,
    reason          TEXT    NOT NULL,
    snapshot_json   TEXT    NOT NULL,
    risk_pct        REAL,
    r_multiple      REAL,
    slippage_bps    REAL,
    error_id        TEXT,
    trade_id        INTEGER REFERENCES trades(trade_id)
);
CREATE INDEX IF NOT EXISTS idx_journal_ts    ON journal(ts_ms);
CREATE INDEX IF NOT EXISTS idx_journal_event ON journal(event);

CREATE TABLE IF NOT EXISTS metrics (
    ts_ms       INTEGER NOT NULL,
    window      TEXT    NOT NULL,
    pf          REAL    NOT NULL,
    win_rate    REAL    NOT NULL,
    avg_win_r   REAL    NOT NULL,
    avg_loss_r  REAL    NOT NULL,
    max_dd      REAL    NOT NULL,
    sharpe      REAL    NOT NULL,
    sortino     REAL    NOT NULL,
    trades      INTEGER NOT NULL,
    PRIMARY KEY (ts_ms, window)
);

CREATE TABLE IF NOT EXISTS regime_history (
    ts_ms          INTEGER PRIMARY KEY,
    regime         TEXT    NOT NULL,
    composite      REAL    NOT NULL,
    structure      REAL    NOT NULL,
    btc_alignment  REAL    NOT NULL,
    vol_expansion  REAL    NOT NULL,
    buyback        REAL    NOT NULL
);

CREATE TABLE IF NOT EXISTS risk_events (
    event_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms          INTEGER NOT NULL,
    kind           TEXT    NOT NULL,
    detail_json    TEXT    NOT NULL,
    error_id       TEXT
);
CREATE INDEX IF NOT EXISTS idx_risk_events_ts ON risk_events(ts_ms);

CREATE TABLE IF NOT EXISTS bot_state (
    state_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms       INTEGER NOT NULL,
    state       TEXT    NOT NULL,
    reason      TEXT    NOT NULL,
    boot_id     TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bot_state_ts ON bot_state(ts_ms);

-- Vol budget (crash-safe; one row per UTC day) -----------------

CREATE TABLE IF NOT EXISTS vol_budget_daily (
    day_utc     TEXT    PRIMARY KEY,
    used        REAL    NOT NULL DEFAULT 0,
    last_update INTEGER NOT NULL
);
