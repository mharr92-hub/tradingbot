"""Append-only trade-event log. Every entry/exit/skip/partial recorded with full snapshot."""
from __future__ import annotations

from decimal import Decimal
from typing import Any


class TradeLog:
    """Append-only trade-event log. Every entry/exit/skip/partial recorded with full snapshot."""

    def __init__(self, store: Any) -> None:
        """Hold store."""
        # TODO
        ...

    def record_entry(
        self,
        fill: Any,
        signal_decision: Any,
        snapshot: Any,
        regime_breakdown: Any,
        risk_pct: float,
        vol_contrib: float,
    ) -> int:
        """Insert into trades + journal; return new trade_id."""
        # TODO
        ...

    def record_partial_fill(self, trade_id: int, partial_fill: Any, reason: str) -> None:
        """Append a 'partial' journal row referencing trade_id."""
        # TODO
        ...

    def record_exit(
        self,
        trade_id: int,
        exit_fill: Any,
        reason: str,
        r_multiple: float,
        slippage_bps: float,
    ) -> None:
        """Update trades row + append 'exit' journal row."""
        # TODO
        ...

    def record_skip(self, signal_decision: Any, snapshot: Any, reason: str) -> None:
        """Append 'skip' journal row when an entry was considered but rejected."""
        # TODO
        ...

    def record_stop_moved(
        self, trade_id: int, old_stop: Decimal, new_stop: Decimal, reason: str
    ) -> None:
        """Append 'stop_moved' journal row + update positions.current_stop."""
        # TODO
        ...
