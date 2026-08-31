"""SQLite persistence gateway for market data, ops events, and runtime state."""
from __future__ import annotations

import logging
import os
import sqlite3
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..exchange.market_data import BookSnapshot, Candle, FundingPoint
from .funding_analytics import (
    DEFAULT_FUNDING_ACCELERATION_LOOKBACK_POINTS,
    DEFAULT_FUNDING_PERCENTILE_LOOKBACK_POINTS,
    FundingAnalytics,
    calculate_funding_analytics,
)

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 3
PROJECT_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = PROJECT_ROOT / "migrations"
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "hype.db"

REQUIRED_TABLES = frozenset(
    {
        "schema_migrations",
        "candles",
        "funding",
        "open_interest",
        "trades",
        "positions",
        "orders",
        "journal",
        "metrics",
        "regime_history",
        "risk_events",
        "bot_state",
        "vol_budget_daily",
        "liquidation_events",
    }
)

TRADE_COLUMNS = frozenset(
    {
        "asset",
        "side",
        "entry_ts_ms",
        "entry_price",
        "entry_size",
        "entry_cloid",
        "stop_price",
        "regime",
        "risk_pct",
        "vol_contrib",
        "snapshot_json",
        "exit_ts_ms",
        "exit_price",
        "exit_reason",
        "realized_pnl",
        "r_multiple",
        "slippage_bps",
        "fees_paid",
        "funding_paid",
        "boot_id",
    }
)
POSITION_COLUMNS = frozenset(
    {
        "asset",
        "side",
        "size",
        "entry_price",
        "entry_ts_ms",
        "current_stop",
        "stop_oid",
        "open_trade_id",
        "last_synced_ms",
    }
)
ORDER_COLUMNS = frozenset(
    {
        "oid",
        "cloid",
        "asset",
        "side",
        "kind",
        "size",
        "price",
        "trigger_price",
        "reduce_only",
        "status",
        "created_ts_ms",
        "updated_ts_ms",
        "trade_id",
    }
)
LIQUIDATION_COLUMNS = frozenset(
    {
        "timestamp_ms",
        "price",
        "side",
        "size",
        "market",
        "source",
    }
)


class StoreError(RuntimeError):
    """Raised when a Store operation fails."""


class MigrationError(StoreError):
    """Raised when a migration cannot be applied safely."""


@dataclass(frozen=True)
class OIPoint:
    """Open-interest sample."""

    asset: str
    ts_ms: int
    oi: Decimal
    source: str = "unknown"
    snapshot_json: str = "{}"

    @property
    def open_interest(self) -> Decimal:
        """Alias for callers that prefer the storage-domain name."""

        return self.oi


@dataclass(frozen=True)
class JournalEntry:
    """One row in the append-only journal table."""

    ts_ms: int
    event: str
    side: str | None
    reason: str
    snapshot_json: str
    risk_pct: float | None
    r_multiple: float | None
    slippage_bps: float | None
    error_id: str | None
    boot_id: str = ""
    trade_id: int | None = None


@dataclass(frozen=True)
class MetricsSnapshot:
    """Aggregated performance metrics over a named window."""

    ts_ms: int
    window: str
    pf: float
    win_rate: float
    avg_win_r: float
    avg_loss_r: float
    max_dd: float
    sharpe: float
    sortino: float
    trades: int


@dataclass(frozen=True)
class RegimePoint:
    """One sample of the regime composite and sub-scores."""

    ts_ms: int
    regime: str
    composite: float
    structure: float
    btc_alignment: float
    vol_expansion: float
    buyback: float
    asset: str = "HYPE"
    reason_codes: str = "[]"
    snapshot_json: str = "{}"


@dataclass(frozen=True)
class RiskEvent:
    """Risk cap breach, kill switch trip, or other risk-engine event."""

    ts_ms: int
    kind: str
    detail_json: str
    error_id: str | None = None


@dataclass(frozen=True)
class LiquidationEvent:
    """One normalized liquidation event from a collection source."""

    timestamp_ms: int
    price: Decimal
    side: str
    size: Decimal
    market: str
    source: str


@dataclass(frozen=True)
class LiquidationCollectionReport:
    """Collection-only health/readiness summary for liquidation storage."""

    collection_frequency: str
    storage_completeness: str
    estimated_days_collected: float
    ready_for_cluster_analysis: bool
    row_count: int
    first_timestamp_ms: int | None
    last_timestamp_ms: int | None
    markets: tuple[str, ...]
    sources: tuple[str, ...]


@dataclass(frozen=True)
class BotStateRow:
    """One append-only state transition."""

    ts_ms: int
    state: str
    reason: str
    boot_id: str


@dataclass(frozen=True)
class DBHealth:
    """SQLite healthcheck result."""

    ok: bool
    db_path: Path
    schema_version: int
    tables_present: tuple[str, ...]
    missing_tables: tuple[str, ...]
    wal_enabled: bool
    foreign_keys_enabled: bool
    error: str | None = None


def _optional_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value))


def _funding_from_row(row: sqlite3.Row) -> FundingPoint:
    return FundingPoint(
        asset=str(row["asset"]),
        ts_ms=int(row["ts_ms"]),
        rate=Decimal(str(row["rate"])),
        premium=_optional_decimal(row["premium"]),
        index_price=_optional_decimal(row["index_price"]),
        source=str(row["source"]),
        snapshot_json=str(row["snapshot_json"]),
    )


def _oi_from_row(row: sqlite3.Row) -> OIPoint:
    return OIPoint(
        asset=str(row["asset"]),
        ts_ms=int(row["ts_ms"]),
        oi=Decimal(str(row["oi"])),
        source=str(row["source"]),
        snapshot_json=str(row["snapshot_json"]),
    )


def default_db_path() -> Path:
    """Return DB_PATH from the environment, or the project-local default."""

    return Path(os.environ.get("DB_PATH", DEFAULT_DB_PATH))


def configure_connection(conn: sqlite3.Connection) -> None:
    """Apply the PRAGMAs every connection must use."""

    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")


def connect(db_path: Path | str) -> sqlite3.Connection:
    """Open and configure a SQLite connection."""

    path = Path(db_path)
    if path.parent != Path("."):
        path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(path, timeout=5.0, detect_types=sqlite3.PARSE_DECLTYPES)
    configure_connection(conn)
    return conn


@contextmanager
def db_connection(db_path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager that opens a configured connection and always closes it."""

    conn = connect(default_db_path() if db_path is None else db_path)
    try:
        yield conn
    finally:
        conn.close()


def _migration_files(migrations_dir: Path = MIGRATIONS_DIR) -> list[tuple[int, Path]]:
    migrations: list[tuple[int, Path]] = []
    for migration_path in sorted(migrations_dir.glob("*.sql")):
        try:
            version = int(migration_path.name.split("_", 1)[0])
        except ValueError:
            logger.warning("Skipping migration with non-numeric prefix: %s", migration_path)
            continue
        migrations.append((version, migration_path))
    return migrations


def _ensure_migrations_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version INTEGER PRIMARY KEY, applied_ts INTEGER NOT NULL)"
    )


def current_version(conn: sqlite3.Connection) -> int:
    """Return the highest applied migration version, or 0 if uninitialized."""

    configure_connection(conn)
    try:
        row = conn.execute("SELECT MAX(version) AS version FROM schema_migrations").fetchone()
    except sqlite3.Error:
        return 0
    if row is None or row["version"] is None:
        return 0
    return int(row["version"])


def apply_migrations(
    conn: sqlite3.Connection,
    migrations_dir: Path = MIGRATIONS_DIR,
    *,
    now_ms: int | None = None,
) -> int:
    """Apply unapplied SQL migrations and record their versions idempotently."""

    configure_connection(conn)
    try:
        with conn:
            _ensure_migrations_table(conn)

        rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
        applied_versions = {int(row["version"]) for row in rows}
        applied_count = 0

        for version, migration_path in _migration_files(migrations_dir):
            if version in applied_versions:
                continue

            sql = migration_path.read_text(encoding="utf-8")
            applied_ts = int(time.time() * 1000) if now_ms is None else now_ms
            try:
                with conn:
                    conn.executescript(sql)
                    conn.execute(
                        "INSERT OR IGNORE INTO schema_migrations(version, applied_ts) VALUES (?, ?)",
                        (version, applied_ts),
                    )
            except sqlite3.Error as exc:
                logger.exception("Migration %s failed: %s", version, migration_path)
                raise MigrationError(f"failed to apply migration {version}") from exc

            applied_versions.add(version)
            applied_count += 1
            logger.info("Applied SQLite migration %s from %s", version, migration_path)

        return applied_count
    except OSError as exc:
        logger.exception("Could not read migrations from %s", migrations_dir)
        raise MigrationError(f"failed to read migrations from {migrations_dir}") from exc


def initialize_database(db_path: Path | str | None = None) -> int:
    """Open the target database and apply pending migrations."""

    with db_connection(db_path) as conn:
        return apply_migrations(conn)


def table_names(conn: sqlite3.Connection) -> set[str]:
    """Return user table names present in the database."""

    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = ? AND name NOT LIKE ?",
        ("table", "sqlite_%"),
    ).fetchall()
    return {str(row["name"]) for row in rows}


def check_db_health(db_path: Path | str | None = None) -> DBHealth:
    """Return schema, PRAGMA, and table-presence health for the database."""

    path = default_db_path() if db_path is None else Path(db_path)
    if not path.exists():
        return DBHealth(
            ok=False,
            db_path=path,
            schema_version=0,
            tables_present=(),
            missing_tables=tuple(sorted(REQUIRED_TABLES)),
            wal_enabled=False,
            foreign_keys_enabled=False,
            error="database file does not exist",
        )

    try:
        with db_connection(path) as conn:
            conn.execute("SELECT 1").fetchone()
            version = current_version(conn)
            tables = table_names(conn)
            missing = tuple(sorted(REQUIRED_TABLES - tables))
            journal_mode_row = conn.execute("PRAGMA journal_mode").fetchone()
            foreign_keys_row = conn.execute("PRAGMA foreign_keys").fetchone()
            wal_enabled = bool(journal_mode_row and str(journal_mode_row[0]).lower() == "wal")
            foreign_keys_enabled = bool(foreign_keys_row and int(foreign_keys_row[0]) == 1)
            ok = version >= SCHEMA_VERSION and not missing and wal_enabled and foreign_keys_enabled
            return DBHealth(
                ok=ok,
                db_path=path,
                schema_version=version,
                tables_present=tuple(sorted(tables)),
                missing_tables=missing,
                wal_enabled=wal_enabled,
                foreign_keys_enabled=foreign_keys_enabled,
            )
    except (OSError, sqlite3.Error) as exc:
        logger.exception("SQLite healthcheck failed for %s", path)
        return DBHealth(
            ok=False,
            db_path=path,
            schema_version=0,
            tables_present=(),
            missing_tables=tuple(sorted(REQUIRED_TABLES)),
            wal_enabled=False,
            foreign_keys_enabled=False,
            error=str(exc),
        )


class Store:
    """Single SQLite gateway. WAL mode, foreign keys, busy timeout, and migrations."""

    def __init__(self, db_path: Path | str | None = None, *, migrate: bool = True) -> None:
        self.db_path = default_db_path() if db_path is None else Path(db_path)
        self._conn = connect(self.db_path)
        if migrate:
            apply_migrations(self._conn)
            self._ensure_regime_history_columns()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Commit on success, roll back and log on failure."""

        try:
            yield self._conn
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            logger.exception("SQLite transaction failed for %s", self.db_path)
            raise

    def apply_migrations(self) -> int:
        """Apply pending migrations using this store connection."""

        return apply_migrations(self._conn)

    def healthcheck(self) -> DBHealth:
        """Return database health for this store path."""

        return check_db_health(self.db_path)

    def table_names(self) -> set[str]:
        """Return tables visible to this store connection."""

        return table_names(self._conn)

    @staticmethod
    def _adapt_value(value: Any) -> Any:
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, bool):
            return int(value)
        return value

    @staticmethod
    def _validate_columns(
        table: str,
        row: dict[str, Any],
        allowed_columns: frozenset[str],
        required_columns: Iterable[str],
    ) -> None:
        if not row:
            raise ValueError(f"{table} row must not be empty")

        unknown = set(row) - allowed_columns
        if unknown:
            raise ValueError(f"{table} row contains unknown columns: {sorted(unknown)}")

        missing = set(required_columns) - set(row)
        if missing:
            raise ValueError(f"{table} row is missing required columns: {sorted(missing)}")

    def _insert_row(
        self,
        table: str,
        row: dict[str, Any],
        allowed_columns: frozenset[str],
        required_columns: Iterable[str],
        *,
        or_replace: bool = False,
    ) -> int:
        self._validate_columns(table, row, allowed_columns, required_columns)
        columns = tuple(row)
        column_sql = ", ".join(columns)
        placeholders = ", ".join("?" for _ in columns)
        verb = "INSERT OR REPLACE" if or_replace else "INSERT"
        values = tuple(self._adapt_value(row[column]) for column in columns)
        sql = f"{verb} INTO {table} ({column_sql}) VALUES ({placeholders})"
        with self.transaction() as conn:
            cursor = conn.execute(sql, values)
        return int(cursor.lastrowid)

    def insert_candle(self, c: Candle) -> None:
        """Insert one candle idempotently."""

        with self.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO candles(asset, interval, open_ts_ms, o, h, l, c, v) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (c.asset, c.interval, c.open_ts_ms, str(c.o), str(c.h), str(c.l), str(c.c), str(c.v)),
            )

    def insert_candles(self, cs: list[Candle]) -> int:
        """Bulk insert candles idempotently and return rows newly inserted."""

        if not cs:
            return 0

        before = self._conn.total_changes
        values = [
            (c.asset, c.interval, c.open_ts_ms, str(c.o), str(c.h), str(c.l), str(c.c), str(c.v))
            for c in cs
        ]
        with self.transaction() as conn:
            conn.executemany(
                "INSERT OR IGNORE INTO candles(asset, interval, open_ts_ms, o, h, l, c, v) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                values,
            )
        return self._conn.total_changes - before

    def insert_funding(self, p: FundingPoint) -> None:
        """Insert one funding point idempotently."""

        with self.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO funding("
                "asset, ts_ms, rate, premium, index_price, source, snapshot_json"
                ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    p.asset,
                    p.ts_ms,
                    str(p.rate),
                    None if p.premium is None else str(p.premium),
                    None if p.index_price is None else str(p.index_price),
                    p.source,
                    p.snapshot_json,
                ),
            )

    def insert_open_interest(self, p: OIPoint) -> None:
        """Insert one open-interest point idempotently."""

        with self.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO open_interest(asset, ts_ms, oi, source, snapshot_json) "
                "VALUES (?, ?, ?, ?, ?)",
                (p.asset, p.ts_ms, str(p.oi), p.source, p.snapshot_json),
            )

    def insert_book_snapshot(self, b: BookSnapshot) -> None:
        """No-op placeholder: book snapshots are not in the Phase 1 schema."""

        logger.debug("Book snapshot persistence is not enabled for %s at %s", b.asset, b.ts_ms)

    def insert_trade(self, trade_row: dict[str, Any]) -> int:
        """Insert a trades row and return trade_id."""

        required = (
            "asset",
            "side",
            "entry_ts_ms",
            "entry_price",
            "entry_size",
            "entry_cloid",
            "stop_price",
            "regime",
            "risk_pct",
            "vol_contrib",
            "snapshot_json",
            "boot_id",
        )
        return self._insert_row("trades", trade_row, TRADE_COLUMNS, required)

    def upsert_position(self, pos_row: dict[str, Any]) -> None:
        """Upsert the single positions row for an asset."""

        self._validate_columns("positions", pos_row, POSITION_COLUMNS, ("asset", "last_synced_ms"))
        columns = tuple(pos_row)
        column_sql = ", ".join(columns)
        placeholders = ", ".join("?" for _ in columns)
        updates = ", ".join(f"{column}=excluded.{column}" for column in columns if column != "asset")
        if not updates:
            raise ValueError("positions row must include at least one non-key column")

        values = tuple(self._adapt_value(pos_row[column]) for column in columns)
        with self.transaction() as conn:
            conn.execute(
                f"INSERT INTO positions ({column_sql}) VALUES ({placeholders}) "
                f"ON CONFLICT(asset) DO UPDATE SET {updates}",
                values,
            )

    def insert_order(self, order_row: dict[str, Any]) -> None:
        """Insert an orders row keyed by oid."""

        required = (
            "oid",
            "cloid",
            "asset",
            "side",
            "kind",
            "size",
            "reduce_only",
            "status",
            "created_ts_ms",
            "updated_ts_ms",
        )
        self._insert_row("orders", order_row, ORDER_COLUMNS, required)

    def append_journal(self, e: JournalEntry) -> int:
        """Append one journal entry and return journal_id."""

        with self.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO journal("
                "ts_ms, boot_id, event, side, reason, snapshot_json, risk_pct, "
                "r_multiple, slippage_bps, error_id, trade_id"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    e.ts_ms,
                    e.boot_id,
                    e.event,
                    e.side,
                    e.reason,
                    e.snapshot_json,
                    e.risk_pct,
                    e.r_multiple,
                    e.slippage_bps,
                    e.error_id,
                    e.trade_id,
                ),
            )
        return int(cursor.lastrowid)

    def insert_journal(
        self,
        event: str,
        reason: str,
        snapshot_json: str,
        *,
        ts_ms: int | None = None,
        boot_id: str = "",
        side: str | None = None,
        risk_pct: float | None = None,
        r_multiple: float | None = None,
        slippage_bps: float | None = None,
        error_id: str | None = None,
        trade_id: int | None = None,
    ) -> int:
        """Convenience journal insert helper."""

        entry = JournalEntry(
            ts_ms=int(time.time() * 1000) if ts_ms is None else ts_ms,
            event=event,
            side=side,
            reason=reason,
            snapshot_json=snapshot_json,
            risk_pct=risk_pct,
            r_multiple=r_multiple,
            slippage_bps=slippage_bps,
            error_id=error_id,
            boot_id=boot_id,
            trade_id=trade_id,
        )
        return self.append_journal(entry)

    def record_metric(self, m: MetricsSnapshot) -> None:
        """Insert or replace metrics for a timestamp and window."""

        with self.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO metrics("
                "ts_ms, window, pf, win_rate, avg_win_r, avg_loss_r, max_dd, sharpe, sortino, trades"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    m.ts_ms,
                    m.window,
                    m.pf,
                    m.win_rate,
                    m.avg_win_r,
                    m.avg_loss_r,
                    m.max_dd,
                    m.sharpe,
                    m.sortino,
                    m.trades,
                ),
            )

    def record_regime(self, p: RegimePoint) -> None:
        """Insert or replace a regime_history row keyed by ts_ms."""

        with self.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO regime_history("
                "ts_ms, asset, regime, composite, structure, btc_alignment, vol_expansion, buyback, "
                "reason_codes, snapshot_json"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    p.ts_ms,
                    p.asset,
                    p.regime,
                    p.composite,
                    p.structure,
                    p.btc_alignment,
                    p.vol_expansion,
                    p.buyback,
                    p.reason_codes,
                    p.snapshot_json,
                ),
            )

    def record_regime_result(self, result: Any) -> None:
        """Persist a RegimeResult-like object to regime_history."""

        import json

        reason_codes = getattr(result, "reason_codes", ())
        if not isinstance(reason_codes, str):
            reason_codes = json.dumps(list(reason_codes), sort_keys=True)
        regime = getattr(result, "regime")
        regime_value = regime.value if hasattr(regime, "value") else str(regime)
        self.record_regime(
            RegimePoint(
                ts_ms=int(getattr(result, "ts_ms")),
                asset=str(getattr(result, "asset", "HYPE")),
                regime=str(regime_value),
                composite=float(getattr(result, "composite")),
                structure=float(getattr(result, "structure")),
                btc_alignment=float(getattr(result, "btc_alignment")),
                vol_expansion=float(getattr(result, "vol_expansion")),
                buyback=float(getattr(result, "buyback")),
                reason_codes=reason_codes,
                snapshot_json=str(getattr(result, "snapshot_json", "{}")),
            )
        )

    def record_risk_event(self, e: RiskEvent) -> int:
        """Append one risk event and return event_id."""

        with self.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO risk_events(ts_ms, kind, detail_json, error_id) VALUES (?, ?, ?, ?)",
                (e.ts_ms, e.kind, e.detail_json, e.error_id),
            )
        return int(cursor.lastrowid)

    def insert_liquidation(self, e: LiquidationEvent) -> int:
        """Append one liquidation event and return liquidation_id."""

        self._validate_liquidation_event(e)
        with self.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO liquidation_events(timestamp_ms, price, side, size, market, source) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (e.timestamp_ms, str(e.price), e.side, str(e.size), e.market, e.source),
            )
        return int(cursor.lastrowid)

    def insert_liquidations(self, events: Iterable[LiquidationEvent]) -> int:
        """Append liquidation events and return inserted row count."""

        rows = []
        for event in events:
            self._validate_liquidation_event(event)
            rows.append(
                (
                    event.timestamp_ms,
                    str(event.price),
                    event.side,
                    str(event.size),
                    event.market,
                    event.source,
                )
            )
        if not rows:
            return 0

        before = self._conn.total_changes
        with self.transaction() as conn:
            conn.executemany(
                "INSERT INTO liquidation_events(timestamp_ms, price, side, size, market, source) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                rows,
            )
        return self._conn.total_changes - before

    def get_bot_state(self) -> BotStateRow | None:
        """Return the latest bot state row, or None when no state exists."""

        row = self._conn.execute(
            "SELECT ts_ms, state, reason, boot_id FROM bot_state "
            "ORDER BY ts_ms DESC, state_id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return BotStateRow(
            ts_ms=int(row["ts_ms"]),
            state=str(row["state"]),
            reason=str(row["reason"]),
            boot_id=str(row["boot_id"]),
        )

    def set_bot_state(self, row: BotStateRow) -> int:
        """Append a bot state transition and return state_id."""

        with self.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO bot_state(ts_ms, state, reason, boot_id) VALUES (?, ?, ?, ?)",
                (row.ts_ms, row.state, row.reason, row.boot_id),
            )
        return int(cursor.lastrowid)

    def read_candles(self, asset: str, interval: str, start_ms: int, end_ms: int) -> list[Candle]:
        """Read candles in [start_ms, end_ms] ordered by open_ts_ms ascending."""

        rows = self._conn.execute(
            "SELECT asset, interval, open_ts_ms, o, h, l, c, v FROM candles "
            "WHERE asset = ? AND interval = ? AND open_ts_ms BETWEEN ? AND ? "
            "ORDER BY open_ts_ms ASC",
            (asset, interval, start_ms, end_ms),
        ).fetchall()
        return [self._candle_from_row(row) for row in rows]

    def query_candles(self, asset: str, interval: str, start_ms: int, end_ms: int) -> list[Candle]:
        """Alias for read_candles used by callers that prefer query naming."""

        return self.read_candles(asset, interval, start_ms, end_ms)

    def query_last_candle(self, asset: str, interval: str) -> Candle | None:
        """Return the most recent candle for asset and interval."""

        row = self._conn.execute(
            "SELECT asset, interval, open_ts_ms, o, h, l, c, v FROM candles "
            "WHERE asset = ? AND interval = ? ORDER BY open_ts_ms DESC LIMIT 1",
            (asset, interval),
        ).fetchone()
        return None if row is None else self._candle_from_row(row)

    def read_funding(self, asset: str, start_ms: int, end_ms: int) -> list[FundingPoint]:
        """Read funding points in [start_ms, end_ms]."""

        rows = self._conn.execute(
            "SELECT asset, ts_ms, rate, premium, index_price, source, snapshot_json FROM funding "
            "WHERE asset = ? AND ts_ms BETWEEN ? AND ? ORDER BY ts_ms ASC",
            (asset, start_ms, end_ms),
        ).fetchall()
        return [
            _funding_from_row(row)
            for row in rows
        ]

    def read_open_interest(self, asset: str, start_ms: int, end_ms: int) -> list[OIPoint]:
        """Read open-interest points in [start_ms, end_ms]."""

        rows = self._conn.execute(
            "SELECT asset, ts_ms, oi, source, snapshot_json FROM open_interest "
            "WHERE asset = ? AND ts_ms BETWEEN ? AND ? ORDER BY ts_ms ASC",
            (asset, start_ms, end_ms),
        ).fetchall()
        return [
            _oi_from_row(row)
            for row in rows
        ]

    def latest_funding(self, asset: str, end_ms: int | None = None) -> FundingPoint | None:
        """Return the latest funding point at or before end_ms."""

        if end_ms is None:
            row = self._conn.execute(
                "SELECT asset, ts_ms, rate, premium, index_price, source, snapshot_json FROM funding "
                "WHERE asset = ? ORDER BY ts_ms DESC LIMIT 1",
                (asset,),
            ).fetchone()
        else:
            row = self._conn.execute(
                "SELECT asset, ts_ms, rate, premium, index_price, source, snapshot_json FROM funding "
                "WHERE asset = ? AND ts_ms <= ? ORDER BY ts_ms DESC LIMIT 1",
                (asset, end_ms),
            ).fetchone()
        return None if row is None else _funding_from_row(row)

    def latest_open_interest(self, asset: str, end_ms: int | None = None) -> OIPoint | None:
        """Return the latest open-interest point at or before end_ms."""

        if end_ms is None:
            row = self._conn.execute(
                "SELECT asset, ts_ms, oi, source, snapshot_json FROM open_interest "
                "WHERE asset = ? ORDER BY ts_ms DESC LIMIT 1",
                (asset,),
            ).fetchone()
        else:
            row = self._conn.execute(
                "SELECT asset, ts_ms, oi, source, snapshot_json FROM open_interest "
                "WHERE asset = ? AND ts_ms <= ? ORDER BY ts_ms DESC LIMIT 1",
                (asset, end_ms),
            ).fetchone()
        return None if row is None else _oi_from_row(row)

    def open_interest_delta(self, asset: str, end_ms: int | None = None) -> Decimal | None:
        """Return latest OI minus the prior OI sample, when both are available."""

        if end_ms is None:
            rows = self._conn.execute(
                "SELECT asset, ts_ms, oi, source, snapshot_json FROM open_interest "
                "WHERE asset = ? ORDER BY ts_ms DESC LIMIT 2",
                (asset,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT asset, ts_ms, oi, source, snapshot_json FROM open_interest "
                "WHERE asset = ? AND ts_ms <= ? ORDER BY ts_ms DESC LIMIT 2",
                (asset, end_ms),
            ).fetchall()
        if len(rows) < 2:
            return None
        return Decimal(str(rows[0]["oi"])) - Decimal(str(rows[1]["oi"]))

    def funding_analytics(
        self,
        asset: str,
        *,
        end_ms: int | None = None,
        percentile_lookback_points: int = DEFAULT_FUNDING_PERCENTILE_LOOKBACK_POINTS,
        acceleration_lookback_points: int = DEFAULT_FUNDING_ACCELERATION_LOOKBACK_POINTS,
    ) -> FundingAnalytics:
        """Compute funding analytics from latest persisted points."""

        limit = max(percentile_lookback_points, acceleration_lookback_points + 1)
        if end_ms is None:
            rows = self._conn.execute(
                "SELECT asset, ts_ms, rate, premium, index_price, source, snapshot_json FROM funding "
                "WHERE asset = ? ORDER BY ts_ms DESC LIMIT ?",
                (asset, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT asset, ts_ms, rate, premium, index_price, source, snapshot_json FROM funding "
                "WHERE asset = ? AND ts_ms <= ? ORDER BY ts_ms DESC LIMIT ?",
                (asset, end_ms, limit),
            ).fetchall()
        points = [_funding_from_row(row) for row in reversed(rows)]
        return calculate_funding_analytics(
            points,
            percentile_lookback_points=percentile_lookback_points,
            acceleration_lookback_points=acceleration_lookback_points,
        )

    def read_journal(self, start_ms: int, end_ms: int) -> Iterator[JournalEntry]:
        """Stream journal entries in time order."""

        cursor = self._conn.execute(
            "SELECT ts_ms, boot_id, event, side, reason, snapshot_json, risk_pct, "
            "r_multiple, slippage_bps, error_id, trade_id "
            "FROM journal WHERE ts_ms BETWEEN ? AND ? ORDER BY ts_ms ASC, journal_id ASC",
            (start_ms, end_ms),
        )
        for row in cursor:
            yield JournalEntry(
                ts_ms=int(row["ts_ms"]),
                event=str(row["event"]),
                side=None if row["side"] is None else str(row["side"]),
                reason=str(row["reason"]),
                snapshot_json=str(row["snapshot_json"]),
                risk_pct=row["risk_pct"],
                r_multiple=row["r_multiple"],
                slippage_bps=row["slippage_bps"],
                error_id=None if row["error_id"] is None else str(row["error_id"]),
                boot_id=str(row["boot_id"]),
                trade_id=None if row["trade_id"] is None else int(row["trade_id"]),
            )

    def read_trades(self, start_ms: int, end_ms: int) -> list[dict[str, Any]]:
        """Return trades whose entry_ts_ms falls in the window."""

        rows = self._conn.execute(
            "SELECT * FROM trades WHERE entry_ts_ms BETWEEN ? AND ? ORDER BY entry_ts_ms ASC",
            (start_ms, end_ms),
        ).fetchall()
        return [dict(row) for row in rows]

    def read_metrics(self, window: str, start_ms: int, end_ms: int) -> list[MetricsSnapshot]:
        """Read metrics snapshots for a named window."""

        rows = self._conn.execute(
            "SELECT ts_ms, window, pf, win_rate, avg_win_r, avg_loss_r, max_dd, sharpe, sortino, trades "
            "FROM metrics WHERE window = ? AND ts_ms BETWEEN ? AND ? ORDER BY ts_ms ASC",
            (window, start_ms, end_ms),
        ).fetchall()
        return [self._metric_from_row(row) for row in rows]

    def latest_metric(self, window: str) -> MetricsSnapshot | None:
        """Return the latest metrics snapshot for a named window."""

        row = self._conn.execute(
            "SELECT ts_ms, window, pf, win_rate, avg_win_r, avg_loss_r, max_dd, sharpe, sortino, trades "
            "FROM metrics WHERE window = ? ORDER BY ts_ms DESC LIMIT 1",
            (window,),
        ).fetchone()
        return None if row is None else self._metric_from_row(row)

    def read_regime_history(self, start_ms: int, end_ms: int) -> list[RegimePoint]:
        """Return regime samples in the window."""

        rows = self._conn.execute(
            "SELECT ts_ms, asset, regime, composite, structure, btc_alignment, vol_expansion, buyback, "
            "reason_codes, snapshot_json "
            "FROM regime_history WHERE ts_ms BETWEEN ? AND ? ORDER BY ts_ms ASC",
            (start_ms, end_ms),
        ).fetchall()
        return [
            RegimePoint(
                ts_ms=int(row["ts_ms"]),
                regime=str(row["regime"]),
                composite=float(row["composite"]),
                structure=float(row["structure"]),
                btc_alignment=float(row["btc_alignment"]),
                vol_expansion=float(row["vol_expansion"]),
                buyback=float(row["buyback"]),
                asset=str(row["asset"]),
                reason_codes=str(row["reason_codes"]),
                snapshot_json=str(row["snapshot_json"]),
            )
            for row in rows
        ]

    def read_risk_events(self, start_ms: int, end_ms: int) -> list[RiskEvent]:
        """Return risk events in the window."""

        rows = self._conn.execute(
            "SELECT ts_ms, kind, detail_json, error_id FROM risk_events "
            "WHERE ts_ms BETWEEN ? AND ? ORDER BY ts_ms ASC, event_id ASC",
            (start_ms, end_ms),
        ).fetchall()
        return [
            RiskEvent(
                ts_ms=int(row["ts_ms"]),
                kind=str(row["kind"]),
                detail_json=str(row["detail_json"]),
                error_id=None if row["error_id"] is None else str(row["error_id"]),
            )
            for row in rows
        ]

    def read_liquidations(
        self,
        start_ms: int,
        end_ms: int,
        *,
        market: str | None = None,
        source: str | None = None,
    ) -> list[LiquidationEvent]:
        """Return liquidation events in the window, optionally filtered by market/source."""

        clauses = ["timestamp_ms BETWEEN ? AND ?"]
        values: list[Any] = [start_ms, end_ms]
        if market is not None:
            clauses.append("market = ?")
            values.append(market)
        if source is not None:
            clauses.append("source = ?")
            values.append(source)

        rows = self._conn.execute(
            "SELECT timestamp_ms, price, side, size, market, source FROM liquidation_events "
            f"WHERE {' AND '.join(clauses)} ORDER BY timestamp_ms ASC, liquidation_id ASC",
            tuple(values),
        ).fetchall()
        return [self._liquidation_from_row(row) for row in rows]

    def liquidation_collection_report(self) -> LiquidationCollectionReport:
        """Return a collection-only summary for liquidation storage."""

        required_columns = {"timestamp_ms", "price", "side", "size", "market", "source"}
        columns = {str(row["name"]) for row in self._conn.execute("PRAGMA table_info(liquidation_events)").fetchall()}
        missing_columns = tuple(sorted(required_columns - columns))
        null_or_blank_rows = 0
        if not missing_columns:
            null_or_blank_rows = int(
                self._conn.execute(
                    "SELECT COUNT(*) AS count FROM liquidation_events "
                    "WHERE timestamp_ms IS NULL OR price IS NULL OR price = '' "
                    "OR side IS NULL OR side = '' OR size IS NULL OR size = '' "
                    "OR market IS NULL OR market = '' OR source IS NULL OR source = ''"
                ).fetchone()["count"]
            )

        summary = self._conn.execute(
            "SELECT COUNT(*) AS count, MIN(timestamp_ms) AS first_ts, MAX(timestamp_ms) AS last_ts "
            "FROM liquidation_events"
        ).fetchone()
        row_count = int(summary["count"])
        first_ts = None if summary["first_ts"] is None else int(summary["first_ts"])
        last_ts = None if summary["last_ts"] is None else int(summary["last_ts"])
        estimated_days = 0.0
        if first_ts is not None and last_ts is not None and last_ts >= first_ts:
            estimated_days = (last_ts - first_ts) / 86_400_000

        markets = tuple(
            str(row["market"])
            for row in self._conn.execute(
                "SELECT DISTINCT market FROM liquidation_events ORDER BY market ASC"
            ).fetchall()
        )
        sources = tuple(
            str(row["source"])
            for row in self._conn.execute(
                "SELECT DISTINCT source FROM liquidation_events ORDER BY source ASC"
            ).fetchall()
        )

        if missing_columns:
            storage_completeness = f"incomplete_missing_columns:{','.join(missing_columns)}"
        elif null_or_blank_rows:
            storage_completeness = f"incomplete_null_or_blank_rows:{null_or_blank_rows}"
        else:
            storage_completeness = "complete"

        if row_count == 0:
            collection_frequency = "event_driven_websocket; no events stored yet"
        elif first_ts is None or last_ts is None or first_ts == last_ts:
            collection_frequency = "event_driven_websocket; single timestamp observed"
        else:
            span_hours = (last_ts - first_ts) / 3_600_000
            events_per_hour = row_count / span_hours if span_hours > 0 else float(row_count)
            collection_frequency = f"event_driven_websocket; observed {events_per_hour:.2f} events/hour"

        return LiquidationCollectionReport(
            collection_frequency=collection_frequency,
            storage_completeness=storage_completeness,
            estimated_days_collected=estimated_days,
            ready_for_cluster_analysis=storage_completeness == "complete" and row_count > 0,
            row_count=row_count,
            first_timestamp_ms=first_ts,
            last_timestamp_ms=last_ts,
            markets=markets,
            sources=sources,
        )

    def close(self) -> None:
        """Close the underlying SQLite connection."""

        self._conn.close()

    @property
    def conn(self) -> sqlite3.Connection:
        """Underlying connection for read-only ad hoc inspection."""

        return self._conn

    def _ensure_regime_history_columns(self) -> None:
        """Add Step 5 regime metadata columns when running against schema v1 DBs."""

        rows = self._conn.execute("PRAGMA table_info(regime_history)").fetchall()
        existing = {str(row["name"]) for row in rows}
        additions = {
            "asset": "ALTER TABLE regime_history ADD COLUMN asset TEXT NOT NULL DEFAULT 'HYPE'",
            "reason_codes": "ALTER TABLE regime_history ADD COLUMN reason_codes TEXT NOT NULL DEFAULT '[]'",
            "snapshot_json": "ALTER TABLE regime_history ADD COLUMN snapshot_json TEXT NOT NULL DEFAULT '{}'",
        }
        with self.transaction() as conn:
            for column, sql in additions.items():
                if column not in existing:
                    conn.execute(sql)

    @staticmethod
    def _candle_from_row(row: sqlite3.Row) -> Candle:
        return Candle(
            asset=str(row["asset"]),
            interval=row["interval"],
            open_ts_ms=int(row["open_ts_ms"]),
            o=Decimal(str(row["o"])),
            h=Decimal(str(row["h"])),
            l=Decimal(str(row["l"])),
            c=Decimal(str(row["c"])),
            v=Decimal(str(row["v"])),
        )

    @staticmethod
    def _metric_from_row(row: sqlite3.Row) -> MetricsSnapshot:
        return MetricsSnapshot(
            ts_ms=int(row["ts_ms"]),
            window=str(row["window"]),
            pf=float(row["pf"]),
            win_rate=float(row["win_rate"]),
            avg_win_r=float(row["avg_win_r"]),
            avg_loss_r=float(row["avg_loss_r"]),
            max_dd=float(row["max_dd"]),
            sharpe=float(row["sharpe"]),
            sortino=float(row["sortino"]),
            trades=int(row["trades"]),
        )

    @staticmethod
    def _validate_liquidation_event(event: LiquidationEvent) -> None:
        if event.timestamp_ms < 0:
            raise ValueError("liquidation timestamp_ms must be non-negative")
        if event.price <= 0:
            raise ValueError("liquidation price must be positive")
        if event.size <= 0:
            raise ValueError("liquidation size must be positive")
        if not event.side:
            raise ValueError("liquidation side must not be empty")
        if not event.market:
            raise ValueError("liquidation market must not be empty")
        if not event.source:
            raise ValueError("liquidation source must not be empty")

    @staticmethod
    def _liquidation_from_row(row: sqlite3.Row) -> LiquidationEvent:
        return LiquidationEvent(
            timestamp_ms=int(row["timestamp_ms"]),
            price=Decimal(str(row["price"])),
            side=str(row["side"]),
            size=Decimal(str(row["size"])),
            market=str(row["market"]),
            source=str(row["source"]),
        )
