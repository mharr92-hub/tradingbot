"""Read-only system health page."""
from __future__ import annotations

import streamlit as st

from ..components import DashboardData, load_dashboard_data, render_health_banner, render_key_value, render_table


def render(data: DashboardData | None = None) -> None:
    """Render SQLite and runtime health."""

    data = data or load_dashboard_data()
    st.header("System Health")
    render_health_banner(data)

    health = {
        "db_path": str(data.db_path),
        "db_ok": data.ok,
        "tables_present": len(data.tables_present),
        "missing_tables": len(data.missing_tables),
        "error": data.error or "",
    }
    render_key_value("SQLite Health", health, "SQLite health is unavailable.")
    render_key_value("Current Bot State", data.current_bot_state, "No bot state has been recorded.")

    missing = [{"table": table} for table in data.missing_tables]
    render_table("Missing Tables", missing, "All required tables are present.")
    render_table("Latest Risk Events", data.latest_risk_events, "No risk events are recorded.")
