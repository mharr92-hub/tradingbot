"""Read-only Hyperliquid Info client wrapper."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Protocol

from hyperliquid.info import Info

Mode = Literal["mainnet", "testnet"]

MAINNET_API_URL = "https://api.hyperliquid.xyz"
TESTNET_API_URL = "https://api.hyperliquid-testnet.xyz"
EMPTY_SPOT_META: dict[str, list[Any]] = {"universe": [], "tokens": []}

logger = logging.getLogger(__name__)


class InfoClient(Protocol):
    """Subset of the Hyperliquid SDK Info API used by this bot."""

    def meta(self) -> dict[str, Any]: ...
    def all_mids(self) -> dict[str, Any]: ...
    def l2_snapshot(self, name: str) -> dict[str, Any]: ...
    def funding_history(self, name: str, startTime: int, endTime: int | None = None) -> list[dict[str, Any]]: ...
    def user_state(self, address: str) -> dict[str, Any]: ...
    def candles_snapshot(self, name: str, interval: str, startTime: int, endTime: int) -> list[dict[str, Any]]: ...
    def meta_and_asset_ctxs(self) -> list[Any] | tuple[Any, Any]: ...


@dataclass(frozen=True)
class HealthStatus:
    """Result of a read-only Info API health check."""

    ok: bool
    mode: Mode
    base_url: str
    error: str | None = None


@dataclass(frozen=True)
class AccountState:
    """Read-only account state response."""

    ok: bool
    address: str | None
    raw: dict[str, Any] | None
    margin_summary: dict[str, Any]
    error: str | None = None


@dataclass(frozen=True)
class Position:
    """Normalized read-only perp position."""

    asset: str
    side: str
    size: Decimal
    entry_price: Decimal | None
    position_value: Decimal | None
    unrealized_pnl: Decimal | None
    liquidation_px: Decimal | None
    leverage: float | None
    raw: dict[str, Any]


class ReadOnlyExchangeError(RuntimeError):
    """Raised when code attempts to access trading functionality in the read-only wrapper."""


class HyperliquidClient:
    """Thin read-only wrapper over Hyperliquid's public Info API.

    No private key is required. No Exchange client is created in Phase 1B Step 3.
    """

    def __init__(
        self,
        wallet_address: str | None = None,
        api_secret: str | None = None,
        mode: Mode = "mainnet",
        *,
        base_url: str | None = None,
        info_client: InfoClient | None = None,
        skip_ws: bool = True,
    ) -> None:
        if mode not in ("mainnet", "testnet"):
            raise ValueError("mode must be mainnet or testnet")

        self.wallet_address = _clean_address(wallet_address)
        self.mode = mode
        self.base_url = base_url or _base_url_for_mode(mode)
        self._injected_info = info_client is not None
        self._skip_ws = skip_ws
        self._info: InfoClient = info_client if info_client is not None else _build_info_client(self.base_url, skip_ws)

        if api_secret:
            logger.warning("Ignoring api_secret: Phase 1B Step 3 is read-only and does not create Exchange")

    @classmethod
    def from_env(cls, *, info_client: InfoClient | None = None) -> HyperliquidClient:
        """Build a read-only client from environment variables."""

        mode = os.environ.get("HL_MODE", "mainnet").lower()
        if mode not in ("mainnet", "testnet"):
            raise ValueError("HL_MODE must be mainnet or testnet")

        base_url_env = "HL_BASE_URL_TESTNET" if mode == "testnet" else "HL_BASE_URL_MAINNET"
        return cls(
            wallet_address=os.environ.get("HL_WALLET_ADDRESS"),
            mode=mode,
            base_url=os.environ.get(base_url_env),
            info_client=info_client,
        )

    @property
    def info(self) -> InfoClient:
        """Read-only market/account Info client."""

        return self._info

    @property
    def exchange(self) -> object:
        """Trading is intentionally unavailable in the read-only wrapper."""

        raise ReadOnlyExchangeError("Exchange/order placement is not implemented in Phase 1B Step 3")

    def reconnect(self) -> None:
        """Recreate the read-only Info client after a transport outage."""

        if self._injected_info:
            logger.info("Skipping reconnect for injected Info client")
            return
        self._info = _build_info_client(self.base_url, self._skip_ws)

    def health(self) -> HealthStatus:
        """Perform a cheap read-only status ping against the Info API."""

        try:
            meta = self.get_meta()
        except Exception as exc:
            logger.exception("Hyperliquid read-only health check failed")
            return HealthStatus(ok=False, mode=self.mode, base_url=self.base_url, error=str(exc))
        ok = isinstance(meta.get("universe"), list)
        return HealthStatus(
            ok=ok,
            mode=self.mode,
            base_url=self.base_url,
            error=None if ok else "meta response missing universe",
        )

    def is_healthy(self) -> bool:
        """Return True if the read-only Info API responds with metadata."""

        return self.health().ok

    def get_meta(self) -> dict[str, Any]:
        """Return Hyperliquid perp metadata."""

        return self.info.meta()

    def get_universe(self) -> list[dict[str, Any]]:
        """Return the perp universe from metadata."""

        universe = self.get_meta().get("universe", [])
        if not isinstance(universe, list):
            raise ValueError("Hyperliquid meta response missing universe list")
        return universe

    def get_mid_price(self, asset: str) -> Decimal:
        """Return the current mid price for an asset from allMids."""

        coin = normalize_asset(asset)
        mids = self.info.all_mids()
        if coin not in mids:
            raise KeyError(f"mid price unavailable for {coin}")
        mid = _to_decimal(mids[coin])
        if mid is None or mid <= 0:
            raise ValueError(f"invalid mid price for {coin}: {mids[coin]}")
        return mid

    def get_l2_book(self, asset: str) -> dict[str, Any]:
        """Return a raw L2 book snapshot for an asset."""

        return self.info.l2_snapshot(normalize_asset(asset))

    def get_funding(self, asset: str) -> Decimal | None:
        """Return current funding from metaAndAssetCtxs when available."""

        ctx = self._asset_ctx(normalize_asset(asset))
        if ctx is None:
            return None
        return _to_decimal(ctx.get("funding") or ctx.get("fundingRate"))

    def get_open_interest(self, asset: str) -> Decimal | None:
        """Return current open interest from metaAndAssetCtxs when available."""

        ctx = self._asset_ctx(normalize_asset(asset))
        if ctx is None:
            return None
        return _to_decimal(ctx.get("openInterest") or ctx.get("open_interest") or ctx.get("oi"))

    def get_account_state(self, address: str | None = None) -> AccountState:
        """Return read-only account state, or a safe error if no address is configured."""

        resolved = _clean_address(address) or self.wallet_address
        if not resolved:
            return AccountState(
                ok=False,
                address=None,
                raw=None,
                margin_summary={},
                error="wallet address is required for account reads",
            )

        try:
            raw = self.info.user_state(resolved)
        except Exception as exc:
            logger.exception("Hyperliquid account state read failed")
            return AccountState(ok=False, address=resolved, raw=None, margin_summary={}, error=str(exc))

        margin_summary = raw.get("marginSummary", {}) if isinstance(raw, dict) else {}
        return AccountState(
            ok=True,
            address=resolved,
            raw=raw,
            margin_summary=margin_summary if isinstance(margin_summary, dict) else {},
            error=None,
        )

    def get_positions(self, address: str | None = None) -> list[Position]:
        """Return normalized read-only positions. Missing addresses return an empty list."""

        state = self.get_account_state(address)
        if not state.ok or state.raw is None:
            logger.warning("Cannot read positions: %s", state.error)
            return []

        raw_positions = state.raw.get("assetPositions", [])
        if not isinstance(raw_positions, list):
            return []
        positions: list[Position] = []
        for raw in raw_positions:
            if not isinstance(raw, dict):
                continue
            position = _position_from_raw(raw)
            if position is not None:
                positions.append(position)
        return positions

    def _asset_ctx(self, asset: str) -> dict[str, Any] | None:
        response = self.info.meta_and_asset_ctxs()
        if not isinstance(response, (list, tuple)) or len(response) < 2:
            raise ValueError("unexpected metaAndAssetCtxs response")

        meta, contexts = response[0], response[1]
        universe = meta.get("universe", []) if isinstance(meta, dict) else []
        if not isinstance(universe, list) or not isinstance(contexts, list):
            raise ValueError("unexpected metaAndAssetCtxs universe/context shape")

        for index, entry in enumerate(universe):
            if not isinstance(entry, dict):
                continue
            if normalize_asset(str(entry.get("name", ""))) == asset and index < len(contexts):
                ctx = contexts[index]
                return ctx if isinstance(ctx, dict) else None
        return None


def normalize_asset(asset: str) -> str:
    """Normalize UI/config symbols to Hyperliquid perp coin names."""

    normalized = asset.upper()
    if normalized.endswith("-PERP"):
        normalized = normalized.removesuffix("-PERP")
    return normalized


def _base_url_for_mode(mode: Mode) -> str:
    return TESTNET_API_URL if mode == "testnet" else MAINNET_API_URL


def _build_info_client(base_url: str, skip_ws: bool) -> InfoClient:
    """Build SDK Info without forcing spot metadata parsing for perp-only reads."""

    try:
        return Info(base_url, skip_ws=skip_ws, spot_meta={key: list(value) for key, value in EMPTY_SPOT_META.items()})
    except TypeError:
        return Info(base_url, skip_ws=skip_ws)


def _clean_address(address: str | None) -> str | None:
    if address is None:
        return None
    stripped = address.strip()
    return stripped or None


def _position_from_raw(raw: dict[str, Any]) -> Position | None:
    position = raw.get("position", raw)
    if not isinstance(position, dict):
        return None

    asset = position.get("coin")
    size = _to_decimal(position.get("szi"))
    if asset is None or size is None or size == 0:
        return None

    side = "long" if size > 0 else "short"
    leverage_value: float | None = None
    leverage = position.get("leverage")
    if isinstance(leverage, dict):
        leverage_raw = leverage.get("value")
        try:
            leverage_value = None if leverage_raw is None else float(leverage_raw)
        except (TypeError, ValueError):
            leverage_value = None

    return Position(
        asset=normalize_asset(str(asset)),
        side=side,
        size=abs(size),
        entry_price=_to_decimal(position.get("entryPx")),
        position_value=_to_decimal(position.get("positionValue")),
        unrealized_pnl=_to_decimal(position.get("unrealizedPnl")),
        liquidation_px=_to_decimal(position.get("liquidationPx")),
        leverage=leverage_value,
        raw=raw,
    )


def _to_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
