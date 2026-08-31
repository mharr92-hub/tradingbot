"""Integration tests for persisted risk state."""
from __future__ import annotations

import json

from src.bot.state import BotState
from src.data.store import Store
from src.risk.circuit import Circuit
from src.risk.vol_budget import VolBudget


def test_persistence_of_risk_event(tmp_path) -> None:
    db_path = tmp_path / "hype.db"

    with Store(db_path) as store:
        circuit = Circuit(store, boot_id="boot-test")
        event_id = circuit.record_risk_event("daily_loss_cap", {"day_loss_pct": 0.03}, ts_ms=1_000)
        events = store.read_risk_events(1_000, 1_000)

    assert event_id is not None
    assert len(events) == 1
    assert events[0].kind == "daily_loss_cap"
    assert json.loads(events[0].detail_json)["day_loss_pct"] == 0.03


def test_circuit_persists_state_transition(tmp_path) -> None:
    db_path = tmp_path / "hype.db"

    with Store(db_path) as store:
        circuit = Circuit(store, boot_id="boot-test")
        circuit.transition(BotState.SYNC, "db ready")
        latest = store.get_bot_state()
        events = store.read_risk_events(0, 9_999_999_999_999)

    assert latest is not None
    assert latest.state == "SYNC"
    assert latest.reason == "db ready"
    assert any(event.kind == "state_transition" for event in events)


def test_vol_budget_persists_daily_usage(tmp_path) -> None:
    db_path = tmp_path / "hype.db"

    with Store(db_path) as store:
        budget = VolBudget(cap=3.0, store=store, day_utc="2026-05-27")
        budget.commit(1.25)
        reloaded = VolBudget(cap=3.0, store=store, day_utc="2026-05-27")

    assert reloaded.used == 1.25
