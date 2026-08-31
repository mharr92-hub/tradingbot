"""Bot runtime state machine."""
from __future__ import annotations

from enum import Enum


class BotState(str, Enum):
    """Bot state machine states."""

    BOOT = "BOOT"  # Initializing, env validation, HL connection
    SYNC = "SYNC"  # Syncing local state with exchange
    READY = "READY"  # Fully synchronized, waiting for signals
    TRADE = "TRADE"  # Active trade in progress
    COOLDOWN = "COOLDOWN"  # Loss cooldown period
    HALT = "HALT"  # Daily/weekly loss limit hit
    PANIC = "PANIC"  # Unrecoverable error; manual intervention required


# Legal state transitions
LEGAL_TRANSITIONS: dict[BotState, set[BotState]] = {
    BotState.BOOT: {BotState.SYNC, BotState.PANIC},
    BotState.SYNC: {BotState.READY, BotState.BOOT, BotState.PANIC},
    BotState.READY: {BotState.TRADE, BotState.HALT, BotState.PANIC},
    BotState.TRADE: {BotState.READY, BotState.COOLDOWN, BotState.HALT, BotState.PANIC},
    BotState.COOLDOWN: {BotState.READY, BotState.HALT, BotState.PANIC},
    BotState.HALT: {BotState.BOOT, BotState.PANIC},
    BotState.PANIC: {BotState.BOOT},
}


__all__ = ["BotState", "LEGAL_TRANSITIONS"]
