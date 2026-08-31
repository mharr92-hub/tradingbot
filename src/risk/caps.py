"""Pre-trade gating: loss caps, trade frequency, position count, and drawdown."""
from __future__ import annotations

import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class TodayStats:
    """Day-scoped counters consumed by RiskCaps."""

    day_pnl: Decimal
    day_loss_pct: float
    week_loss_pct: float
    consec_losses: int
    trades_24h: int
    last_entry_ts_ms: int
    open_position: bool
    drawdown_pct: float = 0.0
    open_positions: int = 0


@dataclass(frozen=True)
class CapCheck:
    """Risk cap decision."""

    allowed: bool
    reason: str


class RiskCaps:
    """Pre-trade gating."""

    def __init__(self, cfg: Any | None = None) -> None:
        risk_cfg = cfg or {}
        self.daily_loss_pct = float(_cfg(risk_cfg, "daily_loss_pct", 0.03))
        self.weekly_loss_pct = float(_cfg(risk_cfg, "weekly_loss_pct", 0.07))
        self.max_drawdown_pct = float(_cfg(risk_cfg, "max_account_drawdown_pct", 0.30))
        self.max_open_positions = int(_cfg(risk_cfg, "max_open_positions", 1))
        self.max_trades_24h = int(_cfg(risk_cfg, "max_trades_24h", 8))
        self.min_gap_between_entries_min = int(_cfg(risk_cfg, "min_gap_between_entries_min", 30))
        self.max_consec_losses = int(_cfg(risk_cfg, "max_consec_losses", 4))

    def can_open_new(
        self, side: str, equity: Decimal, stats: TodayStats, *, now_ms: int | None = None
    ) -> tuple[bool, str]:
        """Check all entry gates. Returns (allowed, reason)."""

        result = self.check(stats, now_ms=now_ms)
        return (result.allowed, result.reason)

    def check(self, stats: TodayStats, *, now_ms: int | None = None) -> CapCheck:
        """Return the first blocking risk cap."""

        current_ms = int(time.time() * 1000) if now_ms is None else now_ms
        open_count = max(stats.open_positions, 1 if stats.open_position else 0)

        if open_count >= self.max_open_positions:
            return CapCheck(False, "max_open_positions")
        if stats.day_loss_pct >= self.daily_loss_pct:
            return CapCheck(False, "daily_loss_cap")
        if stats.week_loss_pct >= self.weekly_loss_pct:
            return CapCheck(False, "weekly_loss_cap")
        if stats.drawdown_pct >= self.max_drawdown_pct:
            return CapCheck(False, "max_drawdown_cap")
        if stats.consec_losses >= self.max_consec_losses:
            return CapCheck(False, "max_consecutive_losses")
        if stats.trades_24h >= self.max_trades_24h:
            return CapCheck(False, "max_trades_24h")
        if stats.last_entry_ts_ms > 0:
            elapsed_ms = current_ms - stats.last_entry_ts_ms
            min_gap_ms = self.min_gap_between_entries_min * 60 * 1000
            if elapsed_ms < min_gap_ms:
                return CapCheck(False, "min_gap_between_entries")
        return CapCheck(True, "ok")


def _cfg(cfg: Any, key: str, default: Any) -> Any:
    if isinstance(cfg, dict):
        return cfg.get(key, default)
    return getattr(cfg, key, default)
