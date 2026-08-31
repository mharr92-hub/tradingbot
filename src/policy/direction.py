"""Immutable direction policy.

Enforced in code, not comments:

- BTC → LONG ONLY
- HYPE → LONG ONLY
- ETH → NO TRADE
- All other cryptos → SHORT ONLY, and ONLY when X_SIGNAL is active
- Without X_SIGNAL → NO TRADE on alts
- No altcoin longs. No BTC shorts. No HYPE shorts.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

Side = Literal["long", "short"]

LONG_ONLY_ASSETS = frozenset({"BTC", "HYPE"})
NO_TRADE_ASSETS = frozenset({"ETH"})
ALLOWED_SIDES: tuple[str, ...] = ("long", "short")


@dataclass(frozen=True)
class PolicyDecision:
    """Result of the direction gate. ``allowed`` is the only authority."""

    allowed: bool
    asset: str
    side: str | None
    reason: str
    x_signal_active: bool
    allowed_sides: frozenset[str]


def normalize_asset(asset: Any) -> str:
    """Normalize exchange symbols to policy keys (BTC, HYPE, ETH, SOL, ...)."""

    text = str(asset or "").strip().upper()
    for suffix in ("-PERP", "PERP", "-USD", "USD", "-USDT", "USDT"):
        if text.endswith(suffix) and text != suffix:
            text = text[: -len(suffix)]
            break
    return text.strip("-") or "UNKNOWN"


def allowed_sides(asset: Any, *, x_signal_active: bool = False) -> frozenset[str]:
    """Return the sides the policy permits for this asset."""

    key = normalize_asset(asset)
    if key in NO_TRADE_ASSETS or key == "UNKNOWN":
        return frozenset()
    if key in LONG_ONLY_ASSETS:
        return frozenset({"long"})
    if x_signal_active:
        return frozenset({"short"})
    return frozenset()


def authorize(
    asset: Any,
    side: Any,
    *,
    x_signal_active: bool = False,
) -> PolicyDecision:
    """Hard-gate an asset/side pair. Fail closed on unknown/missing side."""

    key = normalize_asset(asset)
    permitted = allowed_sides(key, x_signal_active=x_signal_active)
    resolved_side = str(side).lower() if side is not None else None
    reason = _reason(key, resolved_side, permitted, x_signal_active=x_signal_active)
    allowed = resolved_side in permitted
    return PolicyDecision(
        allowed=allowed,
        asset=key,
        side=resolved_side,
        reason=reason if not allowed else "ok",
        x_signal_active=bool(x_signal_active),
        allowed_sides=permitted,
    )


def _reason(
    asset: str,
    side: str | None,
    permitted: frozenset[str],
    *,
    x_signal_active: bool,
) -> str:
    if asset in NO_TRADE_ASSETS:
        return "eth_no_trade" if asset == "ETH" else "asset_no_trade"
    if asset == "UNKNOWN":
        return "asset_unknown"
    if side not in ALLOWED_SIDES:
        return "side_missing_or_invalid"
    if asset == "BTC" and side == "short":
        return "btc_short_forbidden"
    if asset == "HYPE" and side == "short":
        return "hype_short_forbidden"
    if asset not in LONG_ONLY_ASSETS and side == "long":
        return "alt_long_forbidden"
    if asset not in LONG_ONLY_ASSETS | NO_TRADE_ASSETS and not x_signal_active:
        return "x_signal_off_no_alt_trade"
    if side not in permitted:
        return "side_not_allowed"
    return "ok"
