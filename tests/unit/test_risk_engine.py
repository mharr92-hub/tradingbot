"""Unit tests for Phase 1B risk engine."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

import pytest

from src.bot.state import BotState
from src.risk.caps import RiskCaps, TodayStats
from src.risk.circuit import Circuit
from src.risk.kill_switch import KillSwitch
from src.risk.sizing import (
    atr_position_size,
    cap_by_leverage,
    dynamic_risk_multiplier,
    leverage_cap_for_stage,
    risk_pct_for_regime,
    size_from_risk,
)
from src.risk.vol_budget import VolBudget


@dataclass(frozen=True)
class Level:
    price: Decimal
    size: Decimal


@dataclass(frozen=True)
class Book:
    spread_bps: Decimal
    asks: list[Level]


class MemoryStore:
    def __init__(self) -> None:
        self.states = []
        self.events = []

    def get_bot_state(self):
        return self.states[-1] if self.states else None

    def set_bot_state(self, row):
        self.states.append(row)
        return len(self.states)

    def record_risk_event(self, event):
        self.events.append(event)
        return len(self.events)


def clean_stats(**overrides) -> TodayStats:
    values = {
        "day_pnl": Decimal("0"),
        "day_loss_pct": 0.0,
        "week_loss_pct": 0.0,
        "consec_losses": 0,
        "trades_24h": 0,
        "last_entry_ts_ms": 0,
        "open_position": False,
        "drawdown_pct": 0.0,
        "open_positions": 0,
    }
    values.update(overrides)
    return TodayStats(**values)


def test_sizing_calculation() -> None:
    assert size_from_risk(Decimal("1000"), 0.01, Decimal("2"), Decimal("100")) == Decimal("5.00")
    assert risk_pct_for_regime("STRONG_BULL", "long") == 0.015
    assert risk_pct_for_regime("BULL", "long") == 0.010
    assert risk_pct_for_regime("CHOP", "long") == 0.003
    assert risk_pct_for_regime("RISK_OFF", "short") == 0.005
    assert risk_pct_for_regime("RISK_OFF", "short", crash_mode=True) == 0.0075


def test_leverage_cap_by_capital_stage() -> None:
    assert leverage_cap_for_stage(Decimal("100"), "BULL") == 2.0
    assert leverage_cap_for_stage(Decimal("100"), "STRONG_BULL") == 3.0
    assert leverage_cap_for_stage(Decimal("1000"), "BULL") == 3.0
    assert leverage_cap_for_stage(Decimal("1000"), "STRONG_BULL") == 5.0
    assert leverage_cap_for_stage(Decimal("10000"), "BULL") == 5.0
    assert leverage_cap_for_stage(Decimal("10000"), "PARABOLIC") == 10.0

    capped = cap_by_leverage(Decimal("10"), Decimal("100"), 3, Decimal("100"))
    assert capped == Decimal("3")


def test_atr_position_size_applies_leverage_cap() -> None:
    result = atr_position_size(
        equity=Decimal("100"),
        entry_price=Decimal("100"),
        atr=Decimal("0.1"),
        atr_stop_mult=Decimal("1"),
        regime="STRONG_BULL",
        side="long",
        profit_factor=1.4,
    )

    assert result.capped
    assert result.leverage_cap == 3.0
    assert result.notional == Decimal("300")


def test_dynamic_pf_scaling() -> None:
    assert dynamic_risk_multiplier(1.0) == ("defensive", 0.50)
    assert dynamic_risk_multiplier(1.2) == ("normal", 1.00)
    assert dynamic_risk_multiplier(1.5) == ("aggressive", 1.25)
    assert dynamic_risk_multiplier(1.8) == ("max", 1.50)


def test_macro_size_reduction() -> None:
    normal = atr_position_size(
        equity=Decimal("10000"),
        entry_price=Decimal("100"),
        atr=Decimal("2"),
        atr_stop_mult=Decimal("1"),
        regime="BULL",
        side="long",
        profit_factor=1.4,
    )
    macro = atr_position_size(
        equity=Decimal("10000"),
        entry_price=Decimal("100"),
        atr=Decimal("2"),
        atr_stop_mult=Decimal("1"),
        regime="BULL",
        side="long",
        profit_factor=1.4,
        macro_event=True,
    )

    assert macro.risk_pct == normal.risk_pct * 0.5
    assert macro.size == normal.size * Decimal("0.5")


def test_vol_budget_consumes_and_blocks_excess() -> None:
    budget = VolBudget(cap=3.0, day_utc="2026-05-27")

    allowed, contribution = budget.can_take(1.0, 2.0)
    assert allowed
    assert contribution == 2.0

    budget.commit(contribution)
    assert budget.used == 2.0
    assert budget.utilization == pytest.approx(2 / 3)

    blocked, contribution = budget.can_take(1.0, 2.0)
    assert not blocked
    assert contribution == 2.0


def test_daily_weekly_drawdown_and_frequency_caps() -> None:
    caps = RiskCaps()

    assert caps.check(clean_stats(day_loss_pct=0.03)).reason == "daily_loss_cap"
    assert caps.check(clean_stats(week_loss_pct=0.07)).reason == "weekly_loss_cap"
    assert caps.check(clean_stats(drawdown_pct=0.30)).reason == "max_drawdown_cap"
    assert caps.check(clean_stats(open_position=True)).reason == "max_open_positions"
    assert caps.check(clean_stats(trades_24h=8)).reason == "max_trades_24h"
    assert caps.check(clean_stats(last_entry_ts_ms=1_000), now_ms=1_000 + 29 * 60 * 1000).reason == "min_gap_between_entries"
    assert caps.check(clean_stats(), now_ms=10_000).allowed


def test_kill_switch_triggers() -> None:
    kill = KillSwitch()
    wide_book = Book(spread_bps=Decimal("10"), asks=[Level(Decimal("100"), Decimal("1"))])
    thin_book = Book(
        spread_bps=Decimal("1"),
        asks=[Level(Decimal("100"), Decimal("1")), Level(Decimal("110"), Decimal("1"))],
    )

    assert kill.any_tripped({"book": wide_book}) == "spread"
    assert kill.any_tripped({"book": thin_book, "planned_size": Decimal("2")}) == "slippage"
    assert kill.any_tripped({"ws_age_s": 61}) == "heartbeat"
    assert kill.any_tripped({"recent_1m_closes": [Decimal("100"), Decimal("104")]}) == "price_gap"
    assert kill.any_tripped({"current_price": Decimal("100"), "liquidation_price": Decimal("97")}) == "liquidation_buffer"


def test_circuit_state_transitions() -> None:
    store = MemoryStore()
    circuit = Circuit(store, boot_id="boot-test")

    assert circuit.state == BotState.BOOT
    circuit.transition(BotState.SYNC, "db ok")
    circuit.transition(BotState.READY, "synced")
    circuit.transition(BotState.TRADE, "position open")
    circuit.on_loss(-1.0)

    assert circuit.state == BotState.COOLDOWN
    assert "enter" not in circuit.allowed_actions()
    assert len(store.states) == 4
    assert store.events


def test_circuit_rejects_illegal_transition() -> None:
    circuit = Circuit(MemoryStore())

    with pytest.raises(ValueError):
        circuit.transition(BotState.TRADE, "skip required sync")
