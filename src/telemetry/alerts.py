"""Telegram alerts (outbound) + command router (inbound).

Auth: bot only responds to TELEGRAM_ALLOWED_USER_IDS.
Commands: /status /halt /flatten /resume /regime /pf /risk /positions.
"""
from __future__ import annotations

from typing import Any, Literal

Level = Literal["INFO", "WARN", "ERROR", "CRITICAL"]


class TelegramAlerts:
    """Outbound Telegram + inbound command handling. Auth-gated by allowed user id list."""

    def __init__(
        self, bot_token: str, allowed_user_ids: list[int], chat_id: int
    ) -> None:
        """Hold token + allow-list + chat id. Build Application instance."""
        # TODO
        ...

    async def send(self, text: str, level: Level = "INFO") -> None:
        """Rate-limited (drops duplicates within 60s)."""
        # TODO
        ...

    async def notify_entry(self, trade_row: dict[str, Any]) -> None:
        """One-line entry alert."""
        # TODO
        ...

    async def notify_exit(self, trade_row: dict[str, Any], r: float) -> None:
        """One-line exit alert with R multiple."""
        # TODO
        ...

    async def notify_halt(self, reason: str) -> None:
        """WARN-level halt notification."""
        # TODO
        ...

    async def notify_panic(self, reason: str, error_id: str) -> None:
        """CRITICAL-level panic notification with error_id for grepping logs."""
        # TODO
        ...

    async def notify_heartbeat(self, summary: dict[str, Any]) -> None:
        """Hourly summary heartbeat."""
        # TODO
        ...

    async def run_command_loop(self, command_router: Any) -> None:
        """Long-poll incoming commands.

        Route to /status /halt /flatten /resume /regime /pf /risk /positions.
        """
        # TODO
        ...
