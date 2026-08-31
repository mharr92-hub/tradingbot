"""State-machine owner for risk circuit transitions."""
from __future__ import annotations

import json
import time
from typing import Any

from ..bot.state import LEGAL_TRANSITIONS, BotState
from ..data.store import BotStateRow, RiskEvent


class Circuit:
    """Owns risk state transitions and persistence."""

    def __init__(self, store: Any, alerts: Any = None, *, boot_id: str = "") -> None:
        self.store = store
        self.alerts = alerts
        self.boot_id = boot_id
        latest = store.get_bot_state() if hasattr(store, "get_bot_state") else None
        self._state = BotState(latest.state) if latest is not None else BotState.BOOT
        self.consec_losses = 0
        self._kill_switch_hits: dict[str, int] = {}

    @property
    def state(self) -> BotState:
        """Current state."""

        return self._state

    def transition(self, new_state: BotState, reason: str) -> None:
        """Validate transition, persist bot_state, and emit best-effort alert."""

        if new_state not in LEGAL_TRANSITIONS[self._state]:
            raise ValueError(f"illegal transition {self._state.value} -> {new_state.value}")

        old_state = self._state
        self._state = new_state
        ts_ms = int(time.time() * 1000)
        if hasattr(self.store, "set_bot_state"):
            self.store.set_bot_state(
                BotStateRow(ts_ms=ts_ms, state=new_state.value, reason=reason, boot_id=self.boot_id)
            )
        self.record_risk_event(
            "state_transition",
            {"from": old_state.value, "to": new_state.value, "reason": reason},
            ts_ms=ts_ms,
        )
        self._notify(reason)

    def on_loss(self, r_multiple: float) -> None:
        """Track consecutive losses and transition to COOLDOWN on a loss."""

        if r_multiple < 0:
            self.consec_losses += 1
            if self._state == BotState.TRADE:
                self.transition(BotState.COOLDOWN, "loss")
        else:
            self.consec_losses = 0

    def on_daily_loss_breach(self) -> None:
        """Force HALT until next UTC day."""

        if self._state != BotState.HALT:
            self.transition(BotState.HALT, "daily_loss_cap")

    def on_kill_switch(self, name: str) -> None:
        """One hit moves READY/TRADE to cooldown; repeated hits halt."""

        hits = self._kill_switch_hits.get(name, 0) + 1
        self._kill_switch_hits[name] = hits
        self.record_risk_event("kill_switch", {"name": name, "hits": hits})
        if hits >= 2 and self._state != BotState.HALT:
            self.transition(BotState.HALT, f"persistent_kill_switch:{name}")
        elif self._state == BotState.TRADE:
            self.transition(BotState.COOLDOWN, f"kill_switch:{name}")

    def allowed_actions(self) -> set[str]:
        """Return allowed action names for current state."""

        return {
            BotState.BOOT: set(),
            BotState.SYNC: {"read", "cancel"},
            BotState.READY: {"read", "enter", "manage", "cancel"},
            BotState.TRADE: {"read", "manage", "cancel"},
            BotState.COOLDOWN: {"read", "manage", "cancel"},
            BotState.HALT: {"read", "manage", "cancel"},
            BotState.PANIC: {"read", "cancel"},
        }[self._state]

    def record_risk_event(self, kind: str, detail: dict[str, Any], *, ts_ms: int | None = None) -> int | None:
        """Persist a risk event when Store supports it."""

        if not hasattr(self.store, "record_risk_event"):
            return None
        return self.store.record_risk_event(
            RiskEvent(
                ts_ms=int(time.time() * 1000) if ts_ms is None else ts_ms,
                kind=kind,
                detail_json=json.dumps(detail, sort_keys=True),
            )
        )

    def _notify(self, reason: str) -> None:
        if self.alerts is None:
            return
        notify = getattr(self.alerts, "notify_halt", None)
        if self._state == BotState.HALT and notify is not None:
            result = notify(reason)
            close = getattr(result, "close", None)
            if close is not None:
                close()
