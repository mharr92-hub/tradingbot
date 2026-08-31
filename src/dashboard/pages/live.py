"""Live read-only runtime status page."""
from __future__ import annotations

import streamlit as st

from ..components import DashboardData, load_dashboard_data, render_health_banner, render_key_value, render_metric_cards, render_table


def render(data: DashboardData | None = None) -> None:
    """Render current runtime state from SQLite."""

    data = data or load_dashboard_data()
    st.header("Live Runtime")
    render_health_banner(data)
    render_metric_cards(data.latest_metric)

    left, right = st.columns(2)
    with left:
        render_key_value("Current Bot State", data.current_bot_state, "No bot state has been recorded.")
        render_key_value("Latest Regime", data.latest_regime, "No regime decisions have been recorded.")
    with right:
        render_key_value("Vol Budget Status", data.vol_budget_status, "No vol budget row has been recorded.")

    render_table("Open Positions", data.open_positions, "No open positions are recorded in SQLite.")
    render_table("Open Orders", data.open_orders, "No open orders are recorded in SQLite.")
    render_table("Recent Trades", data.recent_trades, "No trades are recorded in SQLite.")
