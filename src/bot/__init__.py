"""Bot startup and state-machine primitives."""

from .startup import boot, connect_hl, sync_state, validate_env, warm_indicators
from .state import BotState, LEGAL_TRANSITIONS

__all__ = [
    "BotState",
    "LEGAL_TRANSITIONS",
    "boot",
    "connect_hl",
    "sync_state",
    "validate_env",
    "warm_indicators",
]
