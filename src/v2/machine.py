"""Chronological V2 setup state machines. Out-of-order or stale → RESET."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from ..policy.rejection import RejectionReason
from .stacks import STACK_HTF_1H_EXEC_15M, STACK_V2_5M


class LongState(str, Enum):
    WAIT_HTF_BULL = "WAIT_HTF_BULL"
    WAIT_LONG_LIQUIDATION = "WAIT_LONG_LIQUIDATION"
    WAIT_ABSORPTION_RECLAIM = "WAIT_ABSORPTION_RECLAIM"
    WAIT_15M_CONFIRMATION = "WAIT_15M_CONFIRMATION"
    WAIT_5M_TRIGGER = "WAIT_5M_TRIGGER"
    VALIDATE_RISK_RR = "VALIDATE_RISK_RR"
    PLACE_ENTRY_LADDER = "PLACE_ENTRY_LADDER"
    MANAGE_POSITION = "MANAGE_POSITION"
    CLOSED = "CLOSED"


class ShortState(str, Enum):
    WAIT_HTF_BEAR = "WAIT_HTF_BEAR"
    WAIT_SHORT_SQUEEZE = "WAIT_SHORT_SQUEEZE"
    WAIT_SHORT_LIQUIDATIONS = "WAIT_SHORT_LIQUIDATIONS"
    WAIT_EXHAUSTION_REJECTION = "WAIT_EXHAUSTION_REJECTION"
    WAIT_15M_CONFIRMATION = "WAIT_15M_CONFIRMATION"
    WAIT_5M_TRIGGER = "WAIT_5M_TRIGGER"
    VALIDATE_RISK_RR = "VALIDATE_RISK_RR"
    PLACE_ENTRY_LADDER = "PLACE_ENTRY_LADDER"
    MANAGE_POSITION = "MANAGE_POSITION"
    CLOSED = "CLOSED"


LONG_ORDER_V2_5M: tuple[str, ...] = (
    "htf",
    "long_liquidation",
    "absorption_reclaim",
    "confirmation_15m",
    "confirmation_5m",
    "validate_rr",
)
SHORT_ORDER_V2_5M: tuple[str, ...] = (
    "htf",
    "short_squeeze",
    "short_liquidation",
    "exhaustion_rejection",
    "confirmation_15m",
    "confirmation_5m",
    "validate_rr",
)
LONG_ORDER_15M: tuple[str, ...] = (
    "htf",
    "long_liquidation",
    "absorption_reclaim",
    "confirmation_15m",
    "validate_rr",
)
SHORT_ORDER_15M: tuple[str, ...] = (
    "htf",
    "short_squeeze",
    "short_liquidation",
    "exhaustion_rejection",
    "confirmation_15m",
    "validate_rr",
)
# Back-compat aliases for the v2_5m sibling.
LONG_ORDER = LONG_ORDER_V2_5M
SHORT_ORDER = SHORT_ORDER_V2_5M

LONG_STATE_FOR_EVENT = {
    "htf": LongState.WAIT_LONG_LIQUIDATION,
    "long_liquidation": LongState.WAIT_ABSORPTION_RECLAIM,
    "absorption_reclaim": LongState.WAIT_15M_CONFIRMATION,
    "confirmation_15m": LongState.WAIT_5M_TRIGGER,
    "confirmation_5m": LongState.VALIDATE_RISK_RR,
    "validate_rr": LongState.PLACE_ENTRY_LADDER,
}
SHORT_STATE_FOR_EVENT = {
    "htf": ShortState.WAIT_SHORT_SQUEEZE,
    "short_squeeze": ShortState.WAIT_SHORT_LIQUIDATIONS,
    "short_liquidation": ShortState.WAIT_EXHAUSTION_REJECTION,
    "exhaustion_rejection": ShortState.WAIT_15M_CONFIRMATION,
    "confirmation_15m": ShortState.WAIT_5M_TRIGGER,
    "confirmation_5m": ShortState.VALIDATE_RISK_RR,
    "validate_rr": ShortState.PLACE_ENTRY_LADDER,
}
LONG_STATE_FOR_EVENT_15M = {
    "htf": LongState.WAIT_LONG_LIQUIDATION,
    "long_liquidation": LongState.WAIT_ABSORPTION_RECLAIM,
    "absorption_reclaim": LongState.WAIT_15M_CONFIRMATION,
    "confirmation_15m": LongState.VALIDATE_RISK_RR,
    "validate_rr": LongState.PLACE_ENTRY_LADDER,
}
SHORT_STATE_FOR_EVENT_15M = {
    "htf": ShortState.WAIT_SHORT_SQUEEZE,
    "short_squeeze": ShortState.WAIT_SHORT_LIQUIDATIONS,
    "short_liquidation": ShortState.WAIT_EXHAUSTION_REJECTION,
    "exhaustion_rejection": ShortState.WAIT_15M_CONFIRMATION,
    "confirmation_15m": ShortState.VALIDATE_RISK_RR,
    "validate_rr": ShortState.PLACE_ENTRY_LADDER,
}

STALE_KIND = {
    "htf": "confirmation",
    "long_liquidation": "liquidation",
    "short_liquidation": "liquidation",
    "short_squeeze": "confirmation",
    "absorption_reclaim": "confirmation",
    "exhaustion_rejection": "confirmation",
    "confirmation_15m": "confirmation",
    "confirmation_5m": "trigger",
    "validate_rr": "pending_entry",
}


@dataclass
class SetupMachine:
    """One setup. Liquidation magnitude alone never advances to PLACE_ENTRY_LADDER."""

    side: str
    state: str
    stack: str = STACK_HTF_1H_EXEC_15M
    last_event_ts_ms: int | None = None
    last_kind: str | None = None
    history: list[tuple[str, int]] = field(default_factory=list)
    rejection: RejectionReason | None = None

    @classmethod
    def start(cls, side: str, *, stack: str = STACK_HTF_1H_EXEC_15M) -> SetupMachine:
        side_key = side.lower()
        initial = LongState.WAIT_HTF_BULL.value if side_key == "long" else ShortState.WAIT_HTF_BEAR.value
        return cls(side=side_key, state=initial, stack=stack)

    def reset(self, *, reason: RejectionReason = RejectionReason.NO_TRADE_SETUP_EXPIRED) -> None:
        self.state = (
            LongState.WAIT_HTF_BULL.value if self.side == "long" else ShortState.WAIT_HTF_BEAR.value
        )
        self.last_event_ts_ms = None
        self.last_kind = None
        self.history.clear()
        self.rejection = reason

    def observe(
        self,
        kind: str,
        timestamp_ms: int,
        *,
        expiration_ms: dict[str, int],
        now_ms: int | None = None,
    ) -> RejectionReason | None:
        """Advance if ``kind`` is the next chronological event. Otherwise RESET."""

        order = _order_for(self.side, self.stack)
        expected = _expected_kind(self.history, order)
        clock = now_ms if now_ms is not None else timestamp_ms

        if self.last_event_ts_ms is not None and self.last_kind is not None:
            window = expiration_ms.get(STALE_KIND.get(self.last_kind, "confirmation"), expiration_ms.get("confirmation", 0))
            if clock - self.last_event_ts_ms > window:
                self.reset(reason=RejectionReason.NO_TRADE_SETUP_EXPIRED)
                return self.rejection

        if kind != expected:
            self.reset(reason=RejectionReason.NO_TRADE_OUT_OF_ORDER)
            return self.rejection
        if self.last_event_ts_ms is not None and timestamp_ms <= self.last_event_ts_ms:
            self.reset(reason=RejectionReason.NO_TRADE_OUT_OF_ORDER)
            return self.rejection

        self.history.append((kind, timestamp_ms))
        self.last_event_ts_ms = timestamp_ms
        self.last_kind = kind
        mapping = _state_map_for(self.side, self.stack)
        self.state = mapping[kind].value
        self.rejection = None
        return None

    @property
    def ready_for_risk(self) -> bool:
        return self.state in {
            LongState.VALIDATE_RISK_RR.value,
            ShortState.VALIDATE_RISK_RR.value,
            LongState.PLACE_ENTRY_LADDER.value,
            ShortState.PLACE_ENTRY_LADDER.value,
        }


def replay_events(
    side: str,
    events: list[tuple[str, int]],
    *,
    expiration_ms: dict[str, int],
    now_ms: int | None = None,
    stack: str = STACK_HTF_1H_EXEC_15M,
) -> SetupMachine:
    """Replay timestamped events. Any violation resets the machine."""

    machine = SetupMachine.start(side, stack=stack)
    for kind, timestamp_ms in events:
        machine.observe(kind, timestamp_ms, expiration_ms=expiration_ms, now_ms=now_ms)
        if machine.rejection is not None:
            return machine
    return machine


def _order_for(side: str, stack: str) -> tuple[str, ...]:
    fifteen = stack != STACK_V2_5M
    if side == "long":
        return LONG_ORDER_15M if fifteen else LONG_ORDER_V2_5M
    return SHORT_ORDER_15M if fifteen else SHORT_ORDER_V2_5M


def _state_map_for(side: str, stack: str) -> dict[str, LongState | ShortState]:
    fifteen = stack != STACK_V2_5M
    if side == "long":
        return LONG_STATE_FOR_EVENT_15M if fifteen else LONG_STATE_FOR_EVENT
    return SHORT_STATE_FOR_EVENT_15M if fifteen else SHORT_STATE_FOR_EVENT


def _expected_kind(history: list[tuple[str, int]], order: tuple[str, ...]) -> str:
    return order[min(len(history), len(order) - 1)] if len(history) < len(order) else order[-1]
