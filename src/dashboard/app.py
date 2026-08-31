"""Streamlit read-only dashboard entry point."""
from __future__ import annotations

import streamlit as st

from .components import load_dashboard_data, render_db_status


PAGES = {
    "Live": "live",
    "Journal": "journal",
    "Metrics": "metrics",
    "System Health": "system_health",
    "Backtest": "backtest",
    "V2": "v2",
    "Settings": "settings",
}


def main() -> None:
    """Render the read-only monitoring dashboard."""

    st.set_page_config(
        page_title="hype-vol-bot monitor",
        page_icon="HB",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    st.title("hype-vol-bot Monitor")
    st.caption("Read-only runtime monitoring from SQLite.")

    data = load_dashboard_data()
    render_db_status(data)

    st.sidebar.title("Navigation")
    page = st.sidebar.radio("Page", list(PAGES))

    if page == "Live":
        from .pages import live

        live.render(data)
    elif page == "Journal":
        from .pages import journal

        journal.render(data)
    elif page == "Metrics":
        from .pages import metrics

        metrics.render(data)
    elif page == "System Health":
        from .pages import system_health

        system_health.render(data)
    elif page == "Backtest":
        from .pages import backtest

        backtest.render(data)
    elif page == "V2":
        from .pages import v2

        v2.render(data)
    elif page == "Settings":
        from .pages import settings

        settings.render(data)


if __name__ == "__main__":
    main()
