"""Timeframe-stack identifiers. One research variant plus the V2 sibling.

Do not invent extra strategies here. Live stays OFF.
"""

from __future__ import annotations

from typing import Any

from .util import get

STACK_HTF_1H_EXEC_15M = "htf_1h_exec_15m"
STACK_V2_5M = "v2_5m"
DEFAULT_STACK = STACK_HTF_1H_EXEC_15M
KNOWN_STACKS = (STACK_HTF_1H_EXEC_15M, STACK_V2_5M)


def resolve_stack(
    snap: Any = None,
    v2: dict[str, Any] | None = None,
    *,
    explicit: str | None = None,
) -> str:
    """Prefer call-site override, then snap, then config, then the new default."""

    if explicit:
        return str(explicit)
    if snap is not None:
        value = get(snap, "stack", None)
        if value:
            return str(value)
    if isinstance(v2, dict) and v2.get("stack"):
        return str(v2["stack"])
    return DEFAULT_STACK


def five_m_is_mandatory(stack: str) -> bool:
    return stack == STACK_V2_5M


def five_m_available(snap: Any) -> bool:
    """False only when the caller marks 5m as missing. Unknown defaults to present."""

    flag = get(snap, "five_m_available", None)
    return flag is not False
