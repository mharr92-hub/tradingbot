"""Read-only Hyperliquid market data feed and candle aggregator."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

import websockets

from ..exchange.hl_client import HyperliquidClient
from ..exchange.market_data import BookLevel, BookSnapshot, Candle, FundingPoint, Interval
from .store import OIPoint, Store

logger = logging.getLogger(__name__)

Handler = Callable[[dict[str, Any]], Awaitable[None]]
Mode = Literal["mainnet", "testnet"]

MAINNET_WS_URL = "wss://api.hyperliquid.xyz/ws"
TESTNET_WS_URL = "wss://api.hyperliquid-testnet.xyz/ws"
INTERVAL_MS: dict[str, int] = {
    "5m": 5 * 60 * 1000,
    "15m": 15 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "4h": 4 * 60 * 60 * 1000,
}
DEFAULT_CHANNELS = ("trades", "l2Book", "activeAssetCtx")


@dataclass(frozen=True)
class FeedConfig:
    """Read-only feed configuration."""

    asset: str = "HYPE"
    mode: Mode = "mainnet"
    ws_url: str | None = None
    aggregate_intervals: tuple[Interval, ...] = ("5m", "15m", "1h", "4h")
    native_candle_intervals: tuple[Interval, ...] = ()
    heartbeat_timeout_s: float = 60.0
    trade_gap_threshold_ms: int = 90_000
    duplicate_cache_size: int = 10_000
    reconnect_initial_s: float = 1.0
    reconnect_max_s: float = 30.0

    def __post_init__(self) -> None:
        asset = normalize_asset(self.asset)
        if asset != "HYPE":
            raise ValueError("WSFeed is locked to HYPE market data only")
        if self.mode not in ("mainnet", "testnet"):
            raise ValueError("mode must be mainnet or testnet")
        unsupported = set(self.aggregate_intervals) - set(INTERVAL_MS)
        if unsupported:
            raise ValueError(f"unsupported aggregate intervals: {sorted(unsupported)}")
        unsupported_native = set(self.native_candle_intervals) - set(INTERVAL_MS)
        if unsupported_native:
            raise ValueError(f"unsupported native candle intervals: {sorted(unsupported_native)}")
        if self.duplicate_cache_size <= 0:
            raise ValueError("duplicate_cache_size must be positive")
        if self.trade_gap_threshold_ms <= 0:
            raise ValueError("trade_gap_threshold_ms must be positive")

    @classmethod
    def from_env(cls, *, asset: str | None = None) -> FeedConfig:
        """Load feed config from environment without requiring wallet credentials."""

        mode = os.environ.get("HL_MODE", "mainnet").lower()
        if mode not in ("mainnet", "testnet"):
            raise ValueError("HL_MODE must be mainnet or testnet")
        return cls(
            asset=asset or os.environ.get("HL_ASSET", "HYPE"),
            mode=mode,
            ws_url=os.environ.get("HL_WS_URL"),
        )

    @property
    def url(self) -> str:
        """Resolved Hyperliquid WebSocket URL."""

        if self.ws_url:
            return self.ws_url
        return TESTNET_WS_URL if self.mode == "testnet" else MAINNET_WS_URL


@dataclass(frozen=True)
class TradeTick:
    """Normalized trade tick used for persistence-safe candle aggregation."""

    asset: str
    ts_ms: int
    price: Decimal
    size: Decimal
    side: str | None
    trade_id: str


@dataclass(frozen=True)
class GapEvent:
    """Detected gap between consecutive trade timestamps."""

    asset: str
    previous_ts_ms: int
    current_ts_ms: int
    gap_ms: int
    threshold_ms: int


@dataclass(frozen=True)
class ReconnectState:
    """Observable reconnect state for health checks and tests."""

    attempts: int = 0
    socket_open: bool = False
    last_error: str | None = None


@dataclass
class _CandleBucket:
    asset: str
    interval: Interval
    open_ts_ms: int
    o: Decimal
    h: Decimal
    l: Decimal
    c: Decimal
    v: Decimal

    @classmethod
    def from_trade(cls, trade: TradeTick, interval: Interval) -> _CandleBucket:
        open_ts_ms = floor_time_ms(trade.ts_ms, INTERVAL_MS[interval])
        return cls(
            asset=trade.asset,
            interval=interval,
            open_ts_ms=open_ts_ms,
            o=trade.price,
            h=trade.price,
            l=trade.price,
            c=trade.price,
            v=trade.size,
        )

    def update(self, trade: TradeTick) -> None:
        self.h = max(self.h, trade.price)
        self.l = min(self.l, trade.price)
        self.c = trade.price
        self.v += trade.size

    def to_candle(self) -> Candle:
        return Candle(
            asset=self.asset,
            interval=self.interval,
            open_ts_ms=self.open_ts_ms,
            o=self.o,
            h=self.h,
            l=self.l,
            c=self.c,
            v=self.v,
        )


def normalize_asset(asset: str) -> str:
    """Normalize config names to Hyperliquid coin names."""

    normalized = asset.upper()
    if normalized.endswith("-PERP"):
        normalized = normalized.removesuffix("-PERP")
    return normalized


def floor_time_ms(ts_ms: int, interval_ms: int) -> int:
    """Return interval open timestamp in ms."""

    return (ts_ms // interval_ms) * interval_ms


class CandleAggregator:
    """Aggregates real trade ticks into closed 5m, 15m, 1h, and 4h candles."""

    def __init__(self, intervals: Iterable[Interval]) -> None:
        self._intervals = tuple(intervals)
        self._buckets: dict[Interval, _CandleBucket] = {}

    def apply_trade(self, trade: TradeTick) -> list[Candle]:
        """Update buckets with one trade and return newly closed candles."""

        closed: list[Candle] = []
        for interval in self._intervals:
            interval_ms = INTERVAL_MS[interval]
            open_ts_ms = floor_time_ms(trade.ts_ms, interval_ms)
            bucket = self._buckets.get(interval)

            if bucket is None:
                self._buckets[interval] = _CandleBucket.from_trade(trade, interval)
                continue

            if open_ts_ms == bucket.open_ts_ms:
                bucket.update(trade)
                continue

            if open_ts_ms > bucket.open_ts_ms:
                closed.append(bucket.to_candle())
                self._buckets[interval] = _CandleBucket.from_trade(trade, interval)
                continue

            logger.warning(
                "Skipping late trade for already-closed candle",
                extra={
                    "asset": trade.asset,
                    "interval": interval,
                    "trade_ts_ms": trade.ts_ms,
                    "bucket_open_ts_ms": bucket.open_ts_ms,
                },
            )

        return closed

    def open_bucket(self, interval: Interval) -> Candle | None:
        """Return the current open bucket as a candle-shaped object for inspection only."""

        bucket = self._buckets.get(interval)
        return None if bucket is None else bucket.to_candle()


class WSFeed:
    """Read-only Hyperliquid WebSocket market data feed for HYPE.

    Reconnect: exponential backoff, max 30s. If no message for >60s, mark unhealthy.
    This class never requires wallet/private-key material and never places orders.
    """

    def __init__(
        self,
        client: HyperliquidClient | None,
        store: Store,
        asset: str = "HYPE",
        *,
        config: FeedConfig | None = None,
    ) -> None:
        self.client = client
        self.store = store
        self.config = config or FeedConfig.from_env(asset=asset)
        self.asset = normalize_asset(self.config.asset)
        if normalize_asset(asset) != self.asset:
            raise ValueError("asset argument must match feed config asset")

        self.aggregator = CandleAggregator(self.config.aggregate_intervals)
        self._handlers: dict[str, list[Handler]] = {}
        self._seen_trade_ids: set[str] = set()
        self._seen_trade_order: deque[str] = deque()
        self._last_trade_ts_ms: int | None = None
        self._last_message_ts_s: float | None = None
        self._shutdown_requested = False
        self._ws: Any | None = None
        self._reconnect_state = ReconnectState()
        self._last_book: BookSnapshot | None = None
        self._last_mid: Decimal | None = None
        self._gaps: list[GapEvent] = []
        self.duplicate_count = 0

    @property
    def ws_url(self) -> str:
        """Resolved read-only WebSocket URL."""

        return self.config.url

    @property
    def reconnect_state(self) -> ReconnectState:
        """Current reconnect state."""

        return self._reconnect_state

    @property
    def last_book(self) -> BookSnapshot | None:
        """Latest validated book snapshot, if any."""

        return self._last_book

    @property
    def last_mid(self) -> Decimal | None:
        """Latest mid price from book or allMids, if any."""

        return self._last_mid

    @property
    def gaps(self) -> tuple[GapEvent, ...]:
        """Detected trade timestamp gaps."""

        return tuple(self._gaps)

    async def subscribe(self, channels: list[str] | None = None) -> None:
        """Subscribe to read-only HYPE market data channels."""

        if self._ws is None:
            raise RuntimeError("cannot subscribe before websocket is connected")

        for payload in self.subscription_payloads(channels):
            await self._ws.send(json.dumps(payload))
            subscription = payload["subscription"]
            logger.info(
                "Subscribed to Hyperliquid channel: endpoint=%s channel=%s payload=%s timestamp_ms=%s",
                self.ws_url,
                subscription.get("type"),
                subscription,
                int(time.time() * 1000),
                extra={"subscription": subscription},
            )

    def subscription_payloads(self, channels: list[str] | None = None) -> list[dict[str, Any]]:
        """Build Hyperliquid read-only subscription payloads."""

        selected = tuple(channels or DEFAULT_CHANNELS)
        payloads: list[dict[str, Any]] = []
        for channel in selected:
            if channel == "trades":
                subscription = {"type": "trades", "coin": self.asset}
                payloads.append({"method": "subscribe", "subscription": subscription})
            elif channel == "l2Book":
                subscription = {"type": "l2Book", "coin": self.asset}
                payloads.append({"method": "subscribe", "subscription": subscription})
            elif channel == "activeAssetCtx":
                subscription = {"type": "activeAssetCtx", "coin": self.asset}
                payloads.append({"method": "subscribe", "subscription": subscription})
            elif channel == "allMids":
                payloads.append({"method": "subscribe", "subscription": {"type": "allMids"}})
            elif channel == "candle":
                for interval in self.config.native_candle_intervals:
                    subscription = {"type": "candle", "coin": self.asset, "interval": interval}
                    payloads.append({"method": "subscribe", "subscription": subscription})
            else:
                raise ValueError(f"unsupported read-only channel: {channel}")
        return payloads

    def register_handler(self, channel: str, handler: Handler) -> None:
        """Register async observers for persisted market data events."""

        self._handlers.setdefault(channel, []).append(handler)

    async def run_forever(self, channels: list[str] | None = None) -> None:
        """Connect, subscribe, process messages, and reconnect with backoff."""

        self._shutdown_requested = False
        while not self._shutdown_requested:
            try:
                logger.info(
                    "Connecting Hyperliquid WS: endpoint=%s asset=%s channels=%s retry_count=%s timestamp_ms=%s",
                    self.ws_url,
                    self.asset,
                    list(channels or DEFAULT_CHANNELS),
                    self._reconnect_state.attempts,
                    int(time.time() * 1000),
                )
                async with websockets.connect(self.ws_url, ping_interval=20, ping_timeout=20) as ws:
                    self._ws = ws
                    self.record_connect()
                    logger.info(
                        "Hyperliquid WS connected: endpoint=%s asset=%s retry_count=%s timestamp_ms=%s",
                        self.ws_url,
                        self.asset,
                        self._reconnect_state.attempts,
                        int(time.time() * 1000),
                    )
                    await self.subscribe(channels)
                    async for raw_message in ws:
                        if self._shutdown_requested:
                            break
                        await self.handle_message(raw_message)
            except asyncio.CancelledError:
                self._shutdown_requested = True
                raise
            except Exception as exc:
                self.record_disconnect(
                    str(exc),
                    exc_type=type(exc).__name__,
                    endpoint=self.ws_url,
                    channel="websocket",
                )
                await self._dispatch(
                    "reconnect",
                    {
                        "attempts": self._reconnect_state.attempts,
                        "last_error": self._reconnect_state.last_error,
                        "exception_type": type(exc).__name__,
                        "endpoint": self.ws_url,
                        "channel": "websocket",
                    },
                )
                if self._shutdown_requested:
                    break
                await asyncio.sleep(self.next_backoff_s())
            finally:
                self._ws = None
                if not self._shutdown_requested:
                    self._reconnect_state = ReconnectState(
                        attempts=self._reconnect_state.attempts,
                        socket_open=False,
                        last_error=self._reconnect_state.last_error,
                    )

    async def stop(self) -> None:
        """Request graceful shutdown and close the socket if it is open."""

        self._shutdown_requested = True
        if self._ws is not None:
            close = getattr(self._ws, "close", None)
            if close is not None:
                result = close()
                if isinstance(result, Awaitable):
                    await result

    def record_connect(self) -> None:
        """Record a successful socket connection."""

        self._reconnect_state = ReconnectState(attempts=0, socket_open=True, last_error=None)
        self._last_message_ts_s = time.monotonic()

    def record_disconnect(
        self,
        error: str,
        *,
        exc_type: str | None = None,
        endpoint: str | None = None,
        channel: str = "websocket",
    ) -> None:
        """Record a disconnect without placing orders or mutating trading state."""

        attempts = self._reconnect_state.attempts + 1
        exception_type = exc_type or "unknown"
        last_error = f"{exception_type}: {error}" if exc_type else error
        self._reconnect_state = ReconnectState(attempts=attempts, socket_open=False, last_error=last_error)
        logger.warning(
            "Hyperliquid market data feed disconnected: endpoint=%s channel=%s retry_count=%s exception_type=%s message=%s timestamp_ms=%s",
            endpoint or self.ws_url,
            channel,
            attempts,
            exception_type,
            error,
            int(time.time() * 1000),
            extra={"attempts": attempts, "error": error, "exception_type": exception_type},
        )

    def next_backoff_s(self) -> float:
        """Current reconnect backoff using exponential growth capped by config."""

        attempt_index = max(self._reconnect_state.attempts - 1, 0)
        delay = self.config.reconnect_initial_s * (2**attempt_index)
        return min(delay, self.config.reconnect_max_s)

    async def handle_message(self, raw_message: str | bytes | dict[str, Any]) -> None:
        """Normalize one WebSocket message and persist validated market data."""

        message = self._decode_message(raw_message)
        if not message:
            return

        self._last_message_ts_s = time.monotonic()
        channel = message.get("channel")
        data = message.get("data")

        if channel == "subscriptionResponse":
            logger.info("Hyperliquid subscription response: %s", data, extra={"data": data})
            await self._dispatch("subscription_confirmed", {"data": data})
            return

        if channel == "trades":
            await self._handle_trades_message(data)
        elif channel == "l2Book":
            await self._handle_book_message(data)
        elif channel == "allMids":
            await self._handle_all_mids_message(data)
        elif channel == "activeAssetCtx":
            await self._handle_active_asset_ctx_message(data)
        elif channel == "candle":
            await self._handle_candle_message(data)
        else:
            logger.debug("Ignoring unsupported market data channel", extra={"channel": channel})

    def handle_trade(self, raw_trade: dict[str, Any]) -> list[Candle]:
        """Validate, deduplicate, aggregate, and persist one trade."""

        trade = self.parse_trade(raw_trade)
        if trade is None:
            return []

        if self._is_duplicate_trade(trade.trade_id):
            self.duplicate_count += 1
            logger.debug("Skipping duplicate trade", extra={"trade_id": trade.trade_id})
            return []

        gap = self._detect_gap(trade)
        if gap is not None:
            self._gaps.append(gap)
            logger.warning("Detected trade data gap", extra=gap.__dict__)

        candles = self.aggregator.apply_trade(trade)
        if candles:
            inserted = self.store.insert_candles(candles)
            logger.info("Persisted closed candles", extra={"count": inserted})
        return candles

    def parse_trade(self, raw_trade: dict[str, Any]) -> TradeTick | None:
        """Parse a Hyperliquid trade message into a normalized tick."""

        asset = normalize_asset(str(raw_trade.get("coin") or raw_trade.get("s") or self.asset))
        if asset != self.asset:
            logger.debug("Skipping trade for unsupported asset", extra={"asset": asset})
            return None

        ts_ms = _first_int(raw_trade, ("time", "ts", "timestamp", "T", "t"))
        price = _first_decimal(raw_trade, ("px", "price", "p"))
        size = _first_decimal(raw_trade, ("sz", "size", "s", "v"))
        if ts_ms is None or price is None or size is None:
            logger.warning("Skipping trade with missing fields", extra={"trade": raw_trade})
            return None
        if price <= 0 or size <= 0:
            logger.warning("Skipping trade with non-positive price or size", extra={"trade": raw_trade})
            return None

        side = raw_trade.get("side")
        trade_id = _trade_id(asset, raw_trade, ts_ms, price, size, None if side is None else str(side))
        return TradeTick(
            asset=asset,
            ts_ms=ts_ms,
            price=price,
            size=size,
            side=None if side is None else str(side),
            trade_id=trade_id,
        )

    def last_message_age_s(self) -> float:
        """Seconds since last received message. Infinite before the first message."""

        if self._last_message_ts_s is None:
            return float("inf")
        return time.monotonic() - self._last_message_ts_s

    def is_healthy(self) -> bool:
        """Return True when the socket is open and heartbeat is fresh."""

        return self._reconnect_state.socket_open and self.last_message_age_s() < self.config.heartbeat_timeout_s

    async def _handle_trades_message(self, data: Any) -> None:
        trades = data if isinstance(data, list) else [data]
        for raw_trade in trades:
            if not isinstance(raw_trade, dict):
                logger.warning("Skipping malformed trade payload", extra={"payload": raw_trade})
                continue
            trade = self.parse_trade(raw_trade)
            if trade is not None and trade.trade_id in self._seen_trade_ids:
                self.duplicate_count += 1
                logger.debug("Skipping duplicate trade", extra={"trade_id": trade.trade_id})
                continue
            candles = self.handle_trade(raw_trade)
            if trade is not None:
                await self._dispatch("trade", {"trade": trade})
            for candle in candles:
                await self._dispatch("candle_close", {"candle": candle, "source": "WS_TRADE_AGGREGATION"})

    async def _handle_book_message(self, data: Any) -> None:
        snapshot = self.parse_book(data)
        if snapshot is None:
            return
        self._last_book = snapshot
        self._last_mid = _book_mid(snapshot)
        self.store.insert_book_snapshot(snapshot)
        await self._dispatch("book", {"book": snapshot, "mid": self._last_mid})

    async def _handle_all_mids_message(self, data: Any) -> None:
        if not isinstance(data, dict):
            logger.warning("Skipping malformed allMids payload", extra={"payload": data})
            return
        mids = data.get("mids", data)
        if not isinstance(mids, dict) or self.asset not in mids:
            logger.debug("allMids payload does not include HYPE")
            return
        mid = _to_decimal(mids[self.asset])
        if mid is None or mid <= 0:
            logger.warning("Skipping invalid HYPE mid price", extra={"mid": mids[self.asset]})
            return
        self._last_mid = mid
        await self._dispatch("mid", {"asset": self.asset, "mid": mid})

    async def _handle_active_asset_ctx_message(self, data: Any) -> None:
        if not isinstance(data, dict):
            logger.warning("Skipping malformed activeAssetCtx payload", extra={"payload": data})
            return
        asset = normalize_asset(str(data.get("coin") or data.get("s") or self.asset))
        if asset != self.asset:
            logger.debug("Skipping activeAssetCtx for unsupported asset", extra={"asset": asset})
            return

        ctx = data.get("ctx", data)
        if not isinstance(ctx, dict):
            logger.warning("Skipping activeAssetCtx without ctx", extra={"payload": data})
            return

        ts_ms = _first_int(data, ("time", "ts", "timestamp")) or int(time.time() * 1000)
        snapshot_json = json.dumps(data, sort_keys=True, default=str)
        funding = _first_decimal(ctx, ("funding", "fundingRate"))
        if funding is not None:
            point = FundingPoint(
                asset=self.asset,
                ts_ms=ts_ms,
                rate=funding,
                premium=_first_decimal(ctx, ("premium", "premiumRate")),
                index_price=_first_decimal(ctx, ("indexPx", "indexPrice", "oraclePx", "oraclePrice")),
                source="HL_WS_ACTIVE_ASSET_CTX",
                snapshot_json=snapshot_json,
            )
            self.store.insert_funding(point)
            await self._dispatch("funding", {"funding": point})

        oi = _first_decimal(ctx, ("openInterest", "open_interest", "oi"))
        if oi is not None:
            point = OIPoint(
                asset=self.asset,
                ts_ms=ts_ms,
                oi=oi,
                source="HL_WS_ACTIVE_ASSET_CTX",
                snapshot_json=snapshot_json,
            )
            self.store.insert_open_interest(point)
            await self._dispatch("open_interest", {"open_interest": point})

        if funding is None and oi is None:
            logger.debug("activeAssetCtx had no funding or open interest fields")

    async def _handle_candle_message(self, data: Any) -> None:
        raw_candles = data if isinstance(data, list) else [data]
        for raw_candle in raw_candles:
            if not isinstance(raw_candle, dict):
                logger.warning("Skipping malformed candle payload", extra={"payload": raw_candle})
                continue
            candle = self.parse_native_candle(raw_candle)
            if candle is None:
                continue
            interval_ms = INTERVAL_MS[candle.interval]
            if candle.open_ts_ms + interval_ms > int(time.time() * 1000):
                logger.debug("Skipping open native candle update", extra={"candle": raw_candle})
                continue
            self.store.insert_candle(candle)
            await self._dispatch("candle_close", {"candle": candle, "source": "WS_NATIVE_CANDLE"})

    def parse_book(self, data: Any) -> BookSnapshot | None:
        """Parse an L2 book message and update the latest midpoint."""

        if not isinstance(data, dict):
            logger.warning("Skipping malformed book payload", extra={"payload": data})
            return None
        asset = normalize_asset(str(data.get("coin") or data.get("s") or self.asset))
        if asset != self.asset:
            logger.debug("Skipping book for unsupported asset", extra={"asset": asset})
            return None
        levels = data.get("levels")
        if not isinstance(levels, list) or len(levels) < 2:
            logger.warning("Skipping book without bid/ask levels", extra={"payload": data})
            return None
        bids = _parse_levels(levels[0])
        asks = _parse_levels(levels[1])
        if not bids or not asks:
            logger.warning("Skipping book without usable bid/ask levels", extra={"payload": data})
            return None
        ts_ms = _first_int(data, ("time", "ts", "timestamp")) or int(time.time() * 1000)
        return BookSnapshot(asset=self.asset, ts_ms=ts_ms, bids=bids, asks=asks)

    def parse_native_candle(self, raw_candle: dict[str, Any]) -> Candle | None:
        """Parse a native Hyperliquid candle into the Store candle format."""

        asset = normalize_asset(str(raw_candle.get("s") or raw_candle.get("coin") or self.asset))
        if asset != self.asset:
            logger.debug("Skipping candle for unsupported asset", extra={"asset": asset})
            return None
        interval = str(raw_candle.get("i") or raw_candle.get("interval"))
        if interval not in INTERVAL_MS:
            logger.debug("Skipping unsupported candle interval", extra={"interval": interval})
            return None
        ts_ms = _first_int(raw_candle, ("t", "open_ts_ms", "openTime"))
        o = _first_decimal(raw_candle, ("o", "open"))
        h = _first_decimal(raw_candle, ("h", "high"))
        l = _first_decimal(raw_candle, ("l", "low"))
        c = _first_decimal(raw_candle, ("c", "close"))
        v = _first_decimal(raw_candle, ("v", "volume"))
        if any(value is None for value in (ts_ms, o, h, l, c, v)):
            logger.warning("Skipping candle with missing fields", extra={"candle": raw_candle})
            return None
        if min(o, h, l, c) <= 0 or v < 0:
            logger.warning("Skipping candle with invalid OHLCV", extra={"candle": raw_candle})
            return None
        return Candle(asset=self.asset, interval=interval, open_ts_ms=ts_ms, o=o, h=h, l=l, c=c, v=v)

    def _is_duplicate_trade(self, trade_id: str) -> bool:
        if trade_id in self._seen_trade_ids:
            return True
        self._seen_trade_ids.add(trade_id)
        self._seen_trade_order.append(trade_id)
        while len(self._seen_trade_order) > self.config.duplicate_cache_size:
            old_id = self._seen_trade_order.popleft()
            self._seen_trade_ids.discard(old_id)
        return False

    def _detect_gap(self, trade: TradeTick) -> GapEvent | None:
        previous_ts = self._last_trade_ts_ms
        if previous_ts is None:
            self._last_trade_ts_ms = trade.ts_ms
            return None
        if trade.ts_ms <= previous_ts:
            return None

        self._last_trade_ts_ms = trade.ts_ms
        gap_ms = trade.ts_ms - previous_ts
        if gap_ms > self.config.trade_gap_threshold_ms:
            return GapEvent(
                asset=trade.asset,
                previous_ts_ms=previous_ts,
                current_ts_ms=trade.ts_ms,
                gap_ms=gap_ms,
                threshold_ms=self.config.trade_gap_threshold_ms,
            )
        return None

    async def _dispatch(self, channel: str, payload: dict[str, Any]) -> None:
        handlers = self._handlers.get(channel, ())
        for handler in handlers:
            try:
                await handler(payload)
            except Exception:
                logger.exception("Market data handler failed", extra={"channel": channel})

    @staticmethod
    def _decode_message(raw_message: str | bytes | dict[str, Any]) -> dict[str, Any] | None:
        if isinstance(raw_message, dict):
            return raw_message
        try:
            text = raw_message.decode("utf-8") if isinstance(raw_message, bytes) else raw_message
            decoded = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError):
            logger.exception("Skipping invalid websocket message")
            return None
        if not isinstance(decoded, dict):
            logger.warning("Skipping non-object websocket message", extra={"payload": decoded})
            return None
        return decoded


def _trade_id(
    asset: str,
    raw_trade: dict[str, Any],
    ts_ms: int,
    price: Decimal,
    size: Decimal,
    side: str | None,
) -> str:
    exchange_id = raw_trade.get("tid") or raw_trade.get("id")
    tx_hash = raw_trade.get("hash")
    if exchange_id is not None or tx_hash is not None:
        return f"{asset}:{tx_hash or ''}:{exchange_id or ''}:{ts_ms}"
    return f"{asset}:{ts_ms}:{price}:{size}:{side or ''}"


def _parse_levels(raw_levels: Any) -> list[BookLevel]:
    if not isinstance(raw_levels, list):
        return []
    levels: list[BookLevel] = []
    for raw_level in raw_levels:
        if not isinstance(raw_level, dict):
            continue
        price = _first_decimal(raw_level, ("px", "price", "p"))
        size = _first_decimal(raw_level, ("sz", "size", "s"))
        if price is None or size is None or price <= 0 or size < 0:
            continue
        levels.append(BookLevel(price=price, size=size))
    return levels


def _book_mid(snapshot: BookSnapshot) -> Decimal:
    return (snapshot.bids[0].price + snapshot.asks[0].price) / Decimal("2")


def _first_decimal(data: dict[str, Any], keys: tuple[str, ...]) -> Decimal | None:
    for key in keys:
        if key in data:
            return _to_decimal(data[key])
    return None


def _first_int(data: dict[str, Any], keys: tuple[str, ...]) -> int | None:
    for key in keys:
        if key not in data:
            continue
        value = data[key]
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    return None


def _to_decimal(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
