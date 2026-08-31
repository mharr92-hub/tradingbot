"""Shared read-only dashboard data access and rendering helpers."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import streamlit as st

from ..data.store import REQUIRED_TABLES, default_db_path


@dataclass(frozen=True)
class DashboardData:
    """SQLite-backed dashboard snapshot."""

    db_path: Path
    ok: bool
    error: str | None
    tables_present: tuple[str, ...]
    missing_tables: tuple[str, ...]
    current_bot_state: dict[str, Any] | None
    latest_regime: dict[str, Any] | None
    latest_risk_events: list[dict[str, Any]]
    latest_journal_entries: list[dict[str, Any]]
    recent_trades: list[dict[str, Any]]
    open_positions: list[dict[str, Any]]
    open_orders: list[dict[str, Any]]
    vol_budget_status: dict[str, Any] | None
    latest_metric: dict[str, Any] | None


def load_dashboard_data(db_path: Path | str | None = None, *, limit: int = 20) -> DashboardData:
    """Load a read-only dashboard snapshot from SQLite."""

    path = default_db_path() if db_path is None else Path(db_path)
    if not path.exists():
        return _empty_data(path, f"database file does not exist: {path}")

    try:
        with _connect_readonly(path) as conn:
            conn.row_factory = sqlite3.Row
            tables = _table_names(conn)
            return DashboardData(
                db_path=path,
                ok=not (REQUIRED_TABLES - tables),
                error=None,
                tables_present=tuple(sorted(tables)),
                missing_tables=tuple(sorted(REQUIRED_TABLES - tables)),
                current_bot_state=_latest_row(
                    conn,
                    tables,
                    "bot_state",
                    "SELECT ts_ms, state, reason, boot_id FROM bot_state "
                    "ORDER BY ts_ms DESC, state_id DESC LIMIT 1",
                ),
                latest_regime=_latest_regime(conn, tables),
                latest_risk_events=_latest_rows(
                    conn,
                    tables,
                    "risk_events",
                    "SELECT ts_ms, kind, detail_json, error_id FROM risk_events "
                    "ORDER BY ts_ms DESC, event_id DESC LIMIT ?",
                    limit,
                ),
                latest_journal_entries=_latest_rows(
                    conn,
                    tables,
                    "journal",
                    "SELECT ts_ms, event, side, reason, risk_pct, r_multiple, slippage_bps, error_id, trade_id "
                    "FROM journal ORDER BY ts_ms DESC, journal_id DESC LIMIT ?",
                    limit,
                ),
                recent_trades=_latest_rows(
                    conn,
                    tables,
                    "trades",
                    "SELECT trade_id, asset, side, entry_ts_ms, entry_price, entry_size, stop_price, regime, "
                    "risk_pct, exit_ts_ms, exit_price, exit_reason, realized_pnl, r_multiple "
                    "FROM trades ORDER BY entry_ts_ms DESC, trade_id DESC LIMIT ?",
                    limit,
                ),
                open_positions=_latest_rows(
                    conn,
                    tables,
                    "positions",
                    "SELECT asset, side, size, entry_price, current_stop, stop_oid, open_trade_id, last_synced_ms "
                    "FROM positions WHERE size IS NOT NULL AND CAST(size AS REAL) != 0 ORDER BY last_synced_ms DESC LIMIT ?",
                    limit,
                ),
                open_orders=_latest_rows(
                    conn,
                    tables,
                    "orders",
                    "SELECT oid, cloid, asset, side, kind, size, price, trigger_price, reduce_only, status, updated_ts_ms "
                    "FROM orders WHERE status NOT IN ('closed', 'cancelled', 'filled') "
                    "ORDER BY updated_ts_ms DESC LIMIT ?",
                    limit,
                ),
                vol_budget_status=_latest_row(
                    conn,
                    tables,
                    "vol_budget_daily",
                    "SELECT day_utc, used, last_update FROM vol_budget_daily ORDER BY day_utc DESC LIMIT 1",
                ),
                latest_metric=_latest_row(
                    conn,
                    tables,
                    "metrics",
                    "SELECT ts_ms, window, pf, win_rate, avg_win_r, avg_loss_r, max_dd, sharpe, sortino, trades "
                    "FROM metrics ORDER BY ts_ms DESC LIMIT 1",
                ),
            )
    except (OSError, sqlite3.Error) as exc:
        return _empty_data(path, str(exc))


def render_db_status(data: DashboardData) -> None:
    """Render database status without exposing secrets."""

    status = "Connected" if data.error is None else "Unavailable"
    st.sidebar.caption(f"SQLite: {status}")
    st.sidebar.caption(str(data.db_path))
    if data.missing_tables:
        st.sidebar.warning(f"Missing tables: {len(data.missing_tables)}")


def render_health_banner(data: DashboardData) -> None:
    """Render a top-level health banner."""

    if data.error:
        st.warning(data.error)
    elif data.missing_tables:
        st.warning("SQLite is reachable, but the schema is incomplete.")
    else:
        st.success("SQLite is reachable and required tables are present.")


def render_key_value(title: str, row: dict[str, Any] | None, empty: str) -> None:
    """Render one dictionary as read-only key/value content."""

    st.subheader(title)
    if not row:
        st.info(empty)
        return
    for key, value in row.items():
        st.write(f"{key}: {value}")


def render_table(title: str, rows: list[dict[str, Any]], empty: str) -> None:
    """Render rows as a read-only Streamlit dataframe or an empty state."""

    st.subheader(title)
    if not rows:
        st.info(empty)
        return
    st.dataframe(rows, use_container_width=True, hide_index=True)


def render_metric_cards(metric: dict[str, Any] | None) -> None:
    """Render latest metrics when present; otherwise show explicit no-data placeholders."""

    st.subheader("Rolling Metrics")
    if not metric:
        cols = st.columns(4)
        cols[0].metric("Profit Factor", "No data")
        cols[1].metric("Win Rate", "No data")
        cols[2].metric("Max Drawdown", "No data")
        cols[3].metric("Trades", "No data")
        return

    cols = st.columns(4)
    cols[0].metric("Profit Factor", metric.get("pf", "No data"))
    cols[1].metric("Win Rate", metric.get("win_rate", "No data"))
    cols[2].metric("Max Drawdown", metric.get("max_dd", "No data"))
    cols[3].metric("Trades", metric.get("trades", "No data"))


def _connect_readonly(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def _empty_data(path: Path, error: str | None) -> DashboardData:
    return DashboardData(
        db_path=path,
        ok=False,
        error=error,
        tables_present=(),
        missing_tables=tuple(sorted(REQUIRED_TABLES)),
        current_bot_state=None,
        latest_regime=None,
        latest_risk_events=[],
        latest_journal_entries=[],
        recent_trades=[],
        open_positions=[],
        open_orders=[],
        vol_budget_status=None,
        latest_metric=None,
    )


def _table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = ? AND name NOT LIKE ?",
        ("table", "sqlite_%"),
    ).fetchall()
    return {str(row["name"]) for row in rows}


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(row["name"]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _latest_regime(conn: sqlite3.Connection, tables: set[str]) -> dict[str, Any] | None:
    if "regime_history" not in tables:
        return None
    available = _columns(conn, "regime_history")
    wanted = (
        "ts_ms",
        "asset",
        "regime",
        "composite",
        "structure",
        "btc_alignment",
        "vol_expansion",
        "buyback",
        "reason_codes",
    )
    selected = [column for column in wanted if column in available]
    if not selected:
        return None
    row = conn.execute(
        f"SELECT {', '.join(selected)} FROM regime_history ORDER BY ts_ms DESC LIMIT 1"
    ).fetchone()
    if row is None:
        return None
    payload = dict(row)
    payload.setdefault("asset", "HYPE")
    payload.setdefault("reason_codes", "[]")
    return payload


def _latest_row(
    conn: sqlite3.Connection,
    tables: set[str],
    table: str,
    sql: str,
) -> dict[str, Any] | None:
    if table not in tables:
        return None
    row = conn.execute(sql).fetchone()
    return None if row is None else dict(row)


def _latest_rows(
    conn: sqlite3.Connection,
    tables: set[str],
    table: str,
    sql: str,
    limit: int,
) -> list[dict[str, Any]]:
    if table not in tables:
        return []
    return [dict(row) for row in conn.execute(sql, (limit,)).fetchall()]
