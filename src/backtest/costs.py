"""Offline cost model: fees, spread, slippage, and optional funding."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..risk.sizing import risk_pct_for_regime, size_from_risk

BPS = Decimal("10000")


@dataclass(frozen=True)
class CostsConfig:
    """Cost assumptions for backtest. Defaults are deliberately pessimistic."""

    taker_fee_bps: float = 3.5
    maker_fee_bps: float = 0.0
    base_slippage_bps: float = 2.0
    spread_bps: float = 1.0
    funding_enabled: bool = True


@dataclass(frozen=True)
class CostBreakdown:
    """Dollar-denominated trade costs."""

    fees: Decimal
    spread: Decimal
    slippage: Decimal
    funding: Decimal

    @property
    def total(self) -> Decimal:
        """Total cost in quote currency."""

        return self.fees + self.spread + self.slippage + self.funding


def slippage_model(features: dict[str, Any], costs: CostsConfig) -> float:
    """Return slippage bps from configured base and optional liquidity features."""

    base = float(costs.base_slippage_bps)
    size = _decimal(features.get("size", features.get("notional", 0)))
    top5_depth = _decimal(features.get("top5_depth_usd", 0))
    volatility_relative = float(features.get("volatility_relative", 1.0) or 1.0)
    if size > 0 and top5_depth > 0:
        liquidity_bps = float((size / top5_depth) * Decimal("50"))
        base = max(base, liquidity_bps)
    if volatility_relative > 1.0:
        base *= min(3.0, volatility_relative)
    return base


def trade_costs(
    *,
    entry_price: Decimal,
    exit_price: Decimal,
    size: Decimal,
    costs: CostsConfig,
    holding_hours: float = 0.0,
    funding_rate: Decimal | None = None,
    slippage_bps: float | None = None,
) -> CostBreakdown:
    """Compute quote-currency costs for one round trip."""

    entry_notional = abs(entry_price * size)
    exit_notional = abs(exit_price * size)
    round_trip_notional = entry_notional + exit_notional
    fee = round_trip_notional * Decimal(str(costs.taker_fee_bps)) / BPS
    spread = round_trip_notional * Decimal(str(costs.spread_bps)) / BPS
    slip_bps = costs.base_slippage_bps if slippage_bps is None else slippage_bps
    slippage = round_trip_notional * Decimal(str(slip_bps)) / BPS
    funding = Decimal("0")
    if costs.funding_enabled and funding_rate is not None and holding_hours > 0:
        intervals = Decimal(str(holding_hours)) / Decimal("8")
        funding = entry_notional * funding_rate * intervals
    return CostBreakdown(fees=fee, spread=spread, slippage=slippage, funding=funding)


def net_pnl_after_costs(
    *,
    side: str,
    entry_price: Decimal,
    exit_price: Decimal,
    size: Decimal,
    costs: CostsConfig,
    holding_hours: float = 0.0,
    funding_rate: Decimal | None = None,
    slippage_bps: float | None = None,
) -> tuple[Decimal, CostBreakdown]:
    """Return net PnL and its cost breakdown."""

    direction = Decimal("1") if side == "long" else Decimal("-1")
    gross = (exit_price - entry_price) * size * direction
    breakdown = trade_costs(
        entry_price=entry_price,
        exit_price=exit_price,
        size=size,
        costs=costs,
        holding_hours=holding_hours,
        funding_rate=funding_rate,
        slippage_bps=slippage_bps,
    )
    return gross - breakdown.total, breakdown


def dynamic_size_from_atr(
    features: dict[str, Any], regime_series: Any, cfg: Any
) -> list[Decimal]:
    """Return risk-sized units from price, ATR, side, and regime lists."""

    equity = _decimal(_cfg(cfg, "equity", 10_000))
    stop_mult = _decimal(_cfg(cfg, "atr_stop_mult", 1.1))
    prices = features.get("close", [])
    atr_values = features.get("atr", [])
    sides = features.get("side", ["long"] * len(prices))
    sizes: list[Decimal] = []
    for index, price in enumerate(prices):
        atr_value = _decimal(atr_values[index] if index < len(atr_values) else 0)
        regime = regime_series[index] if index < len(regime_series) else "CHOP"
        side = sides[index] if index < len(sides) else "long"
        risk_pct = risk_pct_for_regime(str(regime), side)
        sizes.append(size_from_risk(equity, risk_pct, atr_value * stop_mult, _decimal(price)))
    return sizes


def _cfg(cfg: Any, key: str, default: Any) -> Any:
    if isinstance(cfg, dict):
        return cfg.get(key, default)
    return getattr(cfg, key, default)


def _decimal(value: Any) -> Decimal:
    try:
        return value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception:
        return Decimal("0")
