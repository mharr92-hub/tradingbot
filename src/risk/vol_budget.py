"""Daily ATR-normalized risk budget."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class VolBudgetDecision:
    """Vol-budget check result."""

    allowed: bool
    contribution: float
    used_after: float


class VolBudget:
    """Crash-safe daily ATR-weighted risk budget."""

    def __init__(self, cap: float = 3.0, store: object | None = None, *, day_utc: str | None = None) -> None:
        if cap <= 0:
            raise ValueError("cap must be positive")
        self.cap = cap
        self.store = store
        self._fixed_day = day_utc is not None
        self.day_utc = day_utc or _today()
        self.used = self._load_used()

    def maybe_reset(self) -> None:
        """Reset used to 0 if UTC date has advanced."""

        if self._fixed_day:
            return

        today = _today()
        if today != self.day_utc:
            self.day_utc = today
            self.used = 0.0
            self._persist()

    def can_take(
        self, proposed_risk_pct: float, current_atr_norm: float
    ) -> tuple[bool, float]:
        """Return (allowed, would-be contribution)."""

        decision = self.check(proposed_risk_pct, current_atr_norm)
        return (decision.allowed, decision.contribution)

    def check(self, proposed_risk_pct: float, current_atr_norm: float) -> VolBudgetDecision:
        """Return detailed vol-budget decision."""

        self.maybe_reset()
        contribution = max(0.0, proposed_risk_pct) * max(0.0, current_atr_norm)
        used_after = self.used + contribution
        return VolBudgetDecision(
            allowed=used_after <= self.cap,
            contribution=contribution,
            used_after=used_after,
        )

    def commit(self, contribution: float) -> None:
        """Record an actually placed entry contribution."""

        if contribution < 0:
            raise ValueError("contribution must be non-negative")
        self.maybe_reset()
        self.used += contribution
        self._persist()

    @property
    def utilization(self) -> float:
        """used / cap, range [0, 1+]."""

        return self.used / self.cap

    def _load_used(self) -> float:
        if self.store is None or not hasattr(self.store, "conn"):
            return 0.0
        row = self.store.conn.execute(
            "SELECT used FROM vol_budget_daily WHERE day_utc = ?",
            (self.day_utc,),
        ).fetchone()
        if row is None:
            self._persist(used=0.0)
            return 0.0
        return float(row["used"])

    def _persist(self, *, used: float | None = None) -> None:
        if self.store is None or not hasattr(self.store, "transaction"):
            return
        value = self.used if used is None else used
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT INTO vol_budget_daily(day_utc, used, last_update) VALUES (?, ?, ?) "
                "ON CONFLICT(day_utc) DO UPDATE SET used = excluded.used, last_update = excluded.last_update",
                (self.day_utc, value, int(datetime.now(tz=UTC).timestamp() * 1000)),
            )


def _today() -> str:
    return datetime.now(tz=UTC).strftime("%Y-%m-%d")
