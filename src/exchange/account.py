"""Read-only account-level queries. Exchange remains the source of truth."""
from __future__ import annotations

from decimal import Decimal

from .hl_client import AccountState, HyperliquidClient, Position, normalize_asset


class Account:
    """Account-level reads using Hyperliquid's read-only Info API."""

    def __init__(self, client: HyperliquidClient, address: str | None = None) -> None:
        self.client = client
        self.address = address

    def state(self) -> AccountState:
        """Return read-only account state, or a safe error if no address exists."""

        return self.client.get_account_state(self.address)

    def positions(self) -> list[Position]:
        """Return normalized positions. Missing addresses return an empty list."""

        return self.client.get_positions(self.address)

    def equity(self) -> Decimal:
        """Total account value in USDC. Returns 0 when account state is unavailable."""

        state = self.state()
        if not state.ok:
            return Decimal("0")
        return _decimal_from_summary(state.margin_summary, "accountValue")

    def margin_used(self) -> Decimal:
        """USDC currently posted as margin. Returns 0 when unavailable."""

        state = self.state()
        if not state.ok:
            return Decimal("0")
        return _decimal_from_summary(state.margin_summary, "totalMarginUsed")

    def free_margin(self) -> Decimal:
        """Equity minus margin used."""

        return self.equity() - self.margin_used()

    def leverage_used(self, asset: str) -> float:
        """notional / equity for the given asset's position. 0 if flat or unavailable."""

        target = normalize_asset(asset)
        equity = self.equity()
        if equity <= 0:
            return 0.0
        for position in self.positions():
            if position.asset == target and position.position_value is not None:
                return float(position.position_value / equity)
        return 0.0

    def liquidation_price(self, asset: str) -> Decimal | None:
        """Exchange-reported liquidation price for an open position; None if flat."""

        target = normalize_asset(asset)
        for position in self.positions():
            if position.asset == target:
                return position.liquidation_px
        return None


def _decimal_from_summary(summary: dict[str, object], key: str) -> Decimal:
    value = summary.get(key)
    if value is None:
        return Decimal("0")
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal("0")
