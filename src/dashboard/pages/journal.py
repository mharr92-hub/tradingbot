"""Read-only journal and risk event page."""
from __future__ import annotations

import streamlit as st

from ..components import DashboardData, load_dashboard_data, render_health_banner, render_table


def render(data: DashboardData | None = None) -> None:
    """Render journal rows from SQLite."""

    data = data or load_dashboard_data()
    st.header("Journal")
    render_health_banner(data)

    render_table("Latest Journal Entries", data.latest_journal_entries, "No journal entries are recorded.")
    render_table("Latest Risk Events", data.latest_risk_events, "No risk events are recorded.")
    render_table("Recent Trades", data.recent_trades, "No trades are recorded.")
