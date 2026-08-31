"""Read-only V2 constitution observability. Extends the existing dashboard."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import streamlit as st

from ...policy.invariants import load_invariants
from ...policy.language import sanitize_text
from ..components import (
    DashboardData,
    load_dashboard_data,
    render_health_banner,
    render_key_value,
    render_table,
)


def render(data: DashboardData | None = None) -> None:
    """Show regime, gates, liquidation freshness, and constitution flags. No live orders."""

    data = data or load_dashboard_data()
    st.header("V2 Constitution")
    st.caption(sanitize_text("Paper candidate / edge / EV monitor. Not live. Not guaranteed."))
    render_health_banner(data)

    invariants = load_invariants()
    render_key_value(
        "Strategic invariants",
        {
            "paper_only": invariants.paper_only,
            "live_execution": invariants.live_execution,
            "min_net_basket_rr": invariants.min_net_basket_rr_after_costs,
            "never_widen_sl": invariants.never_widen_sl,
            "entry_ladder_rungs": invariants.entry_ladder_rungs,
            "tp_rungs": invariants.tp_rungs,
            "missing_liq_is_not_zero": invariants.missing_liq_is_not_zero,
            "mandatory_gates": ", ".join(invariants.mandatory_gates),
            "stack": invariants.stack,
        },
        "V2 config is unavailable.",
    )
    render_key_value("Latest Regime", data.latest_regime, "No regime decisions are recorded.")
    render_key_value("Vol budget (existing cap)", data.vol_budget_status, "No vol-budget row.")

    liq = _liquidation_freshness(data.db_path)
    render_key_value("Liquidation feed", liq, "liquidation_events table is missing.")
    render_table("Recent trades (planned / journaled)", data.recent_trades, "No trades recorded.")
    render_table("Risk events", data.latest_risk_events, "No risk events recorded.")
    st.info(
        "Eligible vs rejected candidate counts appear here after `uv run -m src.cli.run_v2` "
        "persists research output. Missing liquidation/OI/funding/L2 fails closed (N=0)."
    )


def _liquidation_freshness(db_path: Path) -> dict[str, object]:
    if not db_path.exists():
        return {"ok": False, "error": "db missing"}
    try:
        with sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "liquidation_events" not in tables:
                return {"ok": False, "error": "liquidation_events missing"}
            row = conn.execute(
                "SELECT COUNT(*) AS n, MIN(timestamp_ms) AS first_ts, MAX(timestamp_ms) AS last_ts "
                "FROM liquidation_events"
            ).fetchone()
            return {
                "ok": True,
                "row_count": int(row[0] or 0),
                "first_ts": row[1],
                "last_ts": row[2],
                "missing_liq_treated_as_zero": False,
            }
    except sqlite3.Error as exc:
        return {"ok": False, "error": str(exc)}
