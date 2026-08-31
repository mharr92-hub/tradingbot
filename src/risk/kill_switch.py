"""Per-tick safety checks."""
from __future__ import annotations

from decimal import Decimal
from typing import Any


class KillSwitch:
    """Any tripped check means the engine must refuse new entries."""

    def __init__(self, cfg: Any | None = None) -> None:
        cfg = cfg or {}
        self.spread_bps_max = Decimal(str(_cfg(cfg, "spread_bps_max", 5)))
        self.slippage_est_bps_max = Decimal(str(_cfg(cfg, "slippage_est_bps_max", 15)))
        self.api_latency_max_ms = int(_cfg(cfg, "api_latency_max_ms", 60_000))
        self.ws_age_max_s = float(_cfg(cfg, "ws_age_max_s", 60))
        self.max_gap_pct_1m = Decimal(str(_cfg(cfg, "max_gap_pct_1m", 0.03)))
        self.min_liquidation_buffer_pct = Decimal(str(_cfg(cfg, "min_liquidation_buffer_pct", 0.05)))

    def check_spread(self, book: Any) -> bool:
        """True when spread_bps <= max."""

        spread = _decimal_attr(book, "spread_bps")
        if spread is None:
            return False
        return spread <= self.spread_bps_max

    def check_slippage_estimate(self, book: Any, planned_size: Decimal) -> bool:
        """Estimate slippage from top-of-book depth; True when estimate <= max."""

        if planned_size <= 0:
            return True
        asks = getattr(book, "asks", None)
        if not asks:
            return False

        remaining = planned_size
        best_price = Decimal(str(asks[0].price))
        notional = Decimal("0")
        filled = Decimal("0")
        for level in asks:
            take = min(remaining, Decimal(str(level.size)))
            notional += take * Decimal(str(level.price))
            filled += take
            remaining -= take
            if remaining <= 0:
                break
        if filled < planned_size or filled <= 0:
            return False
        avg_price = notional / filled
        slippage_bps = ((avg_price - best_price) / best_price) * Decimal("10000")
        return slippage_bps <= self.slippage_est_bps_max

    def check_api_latency(self, last_rest_latency_ms: int) -> bool:
        """True if last REST call is within the max latency."""

        return 0 <= last_rest_latency_ms <= self.api_latency_max_ms

    def check_ws_age(self, ws_age_s: float) -> bool:
        """True if last WS message is fresh."""

        return 0 <= ws_age_s <= self.ws_age_max_s

    def check_price_gap(self, recent_1m_closes: list[Decimal]) -> bool:
        """True if the latest 1m move is within max gap percent."""

        if len(recent_1m_closes) < 2:
            return True
        previous = recent_1m_closes[-2]
        latest = recent_1m_closes[-1]
        if previous <= 0:
            return False
        move = abs((latest - previous) / previous)
        return move <= self.max_gap_pct_1m

    def check_liquidation_buffer(self, current_price: Decimal, liquidation_price: Decimal | None) -> bool:
        """True if liquidation buffer is above the minimum."""

        if liquidation_price is None:
            return True
        if current_price <= 0:
            return False
        buffer = abs(current_price - liquidation_price) / current_price
        return buffer >= self.min_liquidation_buffer_pct

    def any_tripped(self, ctx: dict[str, Any]) -> str | None:
        """Return first tripped check name, or None."""

        book = ctx.get("book")
        if book is not None and not self.check_spread(book):
            return "spread"
        if book is not None and "planned_size" in ctx and not self.check_slippage_estimate(book, ctx["planned_size"]):
            return "slippage"
        if "last_rest_latency_ms" in ctx and not self.check_api_latency(int(ctx["last_rest_latency_ms"])):
            return "api_latency"
        if "ws_age_s" in ctx and not self.check_ws_age(float(ctx["ws_age_s"])):
            return "heartbeat"
        if "recent_1m_closes" in ctx and not self.check_price_gap(ctx["recent_1m_closes"]):
            return "price_gap"
        if "current_price" in ctx and not self.check_liquidation_buffer(
            Decimal(str(ctx["current_price"])),
            None if ctx.get("liquidation_price") is None else Decimal(str(ctx["liquidation_price"])),
        ):
            return "liquidation_buffer"
        return None


def _cfg(cfg: Any, key: str, default: Any) -> Any:
    if isinstance(cfg, dict):
        return cfg.get(key, default)
    return getattr(cfg, key, default)


def _decimal_attr(obj: Any, key: str) -> Decimal | None:
    try:
        value = getattr(obj, key)
    except Exception:
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None
