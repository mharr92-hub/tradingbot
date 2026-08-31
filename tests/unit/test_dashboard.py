"""Unit tests for the read-only dashboard surface."""
from __future__ import annotations

import importlib
from pathlib import Path

from src.dashboard.components import load_dashboard_data


DASHBOARD_FILES = [
    Path("src/dashboard/app.py"),
    Path("src/dashboard/components.py"),
    Path("src/dashboard/pages/live.py"),
    Path("src/dashboard/pages/backtest.py"),
    Path("src/dashboard/pages/journal.py"),
    Path("src/dashboard/pages/metrics.py"),
    Path("src/dashboard/pages/settings.py"),
    Path("src/dashboard/pages/system_health.py"),
]


def test_dashboard_pages_import() -> None:
    modules = [
        "src.dashboard.app",
        "src.dashboard.components",
        "src.dashboard.pages.live",
        "src.dashboard.pages.backtest",
        "src.dashboard.pages.journal",
        "src.dashboard.pages.metrics",
        "src.dashboard.pages.settings",
        "src.dashboard.pages.system_health",
    ]

    for module_name in modules:
        module = importlib.import_module(module_name)
        assert module is not None


def test_missing_db_is_safe_empty_state(tmp_path) -> None:
    missing_db = tmp_path / "missing.db"

    data = load_dashboard_data(missing_db)

    assert not data.ok
    assert data.error is not None
    assert data.current_bot_state is None
    assert data.latest_risk_events == []
    assert not missing_db.exists()


def test_dashboard_exposes_no_trading_controls() -> None:
    forbidden = (
        "st.button",
        "st.form_submit_button",
        ".place_market(",
        ".place_reduce_only_stop(",
        ".place_tp_ladder(",
        ".cancel_all_for_asset(",
        "private_key",
        "api_secret",
    )

    for path in DASHBOARD_FILES:
        source = path.read_text(encoding="utf-8").lower()
        for token in forbidden:
            assert token.lower() not in source, f"{token} found in {path}"
