"""Auditable V2 trade candidate. Reconstructable by trade_id."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any

from ulid import ULID

from ..policy.rejection import RejectionReason


@dataclass(frozen=True)
class LadderRung:
    """One preplanned entry or take-profit."""

    index: int
    price: Decimal | None
    weight: float
    r_multiple: float | None
    structural: bool
    filled: bool = False


@dataclass(frozen=True)
class LiquidationFields:
    """Adaptive liquidation snapshot logged for every candidate."""

    side: str | None
    notional: Decimal | None
    percentile: float | None
    z_score: float | None
    vs_oi: float | None
    vs_volume: float | None
    location: str | None
    reaction: str | None
    significant: bool
    flip: bool
    missing: tuple[str, ...]
    timestamp_ms: int | None


@dataclass
class TradeCandidate:
    """V2 trade object. Eligible only when every mandatory gate passes."""

    trade_id: str
    symbol: str
    side: str | None
    strategy: str
    regime_4h: str | None
    trend_1h: str | None
    c1_type: str | None
    c1_pass: bool
    c2_type: str | None
    c2_pass: bool
    liquidation: LiquidationFields
    entries: tuple[LadderRung, ...]
    stop_loss: Decimal | None
    tps: tuple[LadderRung, ...]
    entry_weights: tuple[float, ...]
    tp_weights: tuple[float, ...]
    weighted_average_entry: Decimal | None
    gross_basket_r: float | None
    net_basket_r: float | None
    cost_r: float | None
    data_quality: str
    eligible: bool
    rejection_reason: RejectionReason
    missing_data: tuple[str, ...]
    state: str
    process_quality: str
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """JSON-friendly reconstruction payload."""

        payload = asdict(self)
        payload["rejection_reason"] = self.rejection_reason.value
        payload["stop_loss"] = str(self.stop_loss) if self.stop_loss is not None else None
        payload["weighted_average_entry"] = (
            str(self.weighted_average_entry) if self.weighted_average_entry is not None else None
        )
        payload["liquidation"]["notional"] = (
            str(self.liquidation.notional) if self.liquidation.notional is not None else None
        )
        for key in ("entries", "tps"):
            for rung in payload[key]:
                if rung.get("price") is not None:
                    rung["price"] = str(rung["price"])
        return payload


def new_trade_id() -> str:
    """Stable ULID for reconstructable candidates."""

    return str(ULID())


def empty_liquidation(*, missing: tuple[str, ...] = ()) -> LiquidationFields:
    return LiquidationFields(
        side=None,
        notional=None,
        percentile=None,
        z_score=None,
        vs_oi=None,
        vs_volume=None,
        location=None,
        reaction=None,
        significant=False,
        flip=False,
        missing=missing,
        timestamp_ms=None,
    )
