"""Integration test: verify bootstrap flow."""
from __future__ import annotations


def test_bootstrap_imports() -> None:
    """Verify bootstrap sequence imports."""
    from src.bot import BotState, LEGAL_TRANSITIONS

    assert BotState.BOOT in LEGAL_TRANSITIONS
    assert BotState.SYNC in LEGAL_TRANSITIONS[BotState.BOOT]
    assert BotState.PANIC in LEGAL_TRANSITIONS[BotState.BOOT]
