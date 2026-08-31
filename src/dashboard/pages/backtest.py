"""Read-only backtest results page."""
from __future__ import annotations

import streamlit as st

from ..components import DashboardData, load_dashboard_data, render_health_banner, render_metric_cards, render_table


def render(data: DashboardData | None = None) -> None:
    """Render persisted backtest-like metrics when SQLite contains them."""

    data = data or load_dashboard_data()
    st.header("Backtest")
    render_health_banner(data)
    st.info("Backtest reporting is read-only and only shows rows already persisted to SQLite.")

    render_metric_cards(data.latest_metric)
    render_table("Trades", data.recent_trades, "No trade rows are available for backtest review.")
