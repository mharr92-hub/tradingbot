"""Read-only settings visibility page."""
from __future__ import annotations

import streamlit as st

from ..components import DashboardData, load_dashboard_data, render_health_banner, render_key_value, render_table


def render(data: DashboardData | None = None) -> None:
    """Render settings that are observable from SQLite only."""

    data = data or load_dashboard_data()
    st.header("Settings")
    render_health_banner(data)
    st.info("This page is read-only. Strategy and risk configuration files are not edited here.")

    sqlite_scope = {
        "source": "SQLite",
        "db_path": str(data.db_path),
        "mode": "monitor",
        "secrets_visible": "no",
        "actions_enabled": "no",
    }
    render_key_value("Dashboard Scope", sqlite_scope, "Dashboard scope is unavailable.")

    tables = [{"table": table} for table in data.tables_present]
    render_table("SQLite Tables", tables, "No SQLite tables are available.")
