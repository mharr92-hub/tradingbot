"""Read-only metrics page."""
from __future__ import annotations

import streamlit as st

from ..components import DashboardData, load_dashboard_data, render_health_banner, render_key_value, render_metric_cards, render_table


def render(data: DashboardData | None = None) -> None:
    """Render performance metrics stored in SQLite."""

    data = data or load_dashboard_data()
    st.header("Metrics")
    render_health_banner(data)
    render_metric_cards(data.latest_metric)
    render_key_value("Latest Regime", data.latest_regime, "No regime decisions are recorded.")
    render_table("Recent Trades", data.recent_trades, "No completed or open trades are recorded.")
    render_table("Risk Events", data.latest_risk_events, "No risk events are recorded.")
