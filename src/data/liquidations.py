"""Passive liquidation event collection.

This module only normalizes and stores liquidation events. It does not create
signals, entries, strategy decisions, risk decisions, or orders.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import websockets

from .store import LiquidationCollectionReport, LiquidationEvent, Store

logger = logging.getLogger(__name__)

Handler = Callable[[dict[str, Any]], Awaitable[None]]

DEFAULT_LIQUIDATION_WS_URL = "wss://api.hypedexer.com/ws"
DEFAULT_LIQUIDATION_SOURCE = "hypedexer"


@dataclass(frozen=True)
class LiquidationCollectorConfig:
    """Read-only liquidation collector configuration."""

    ws_url: str = DEFAULT_LIQUIDATION_WS_URL
    source: str = DEFAULT_LIQUIDATION_SOURCE
    api_key: str | None = None
    amount_dollars: Decimal | None = None
    heartbeat_timeout_s: float = 60.0
    reconnect_initial_s: float = 1.0
    reconnect_max_s: float = 30.0

    @classmethod
    def from_env(cls) -> LiquidationCollectorConfig:
        """Load collector config from environment variables."""

        return cls(
            ws_url=os.environ.get("LIQUIDATION_WS_URL", DEFAULT_LIQUIDATION_WS_URL),
            source=os.environ.get("LIQUIDATION_SOURCE", DEFAULT_LIQUIDATION_SOURCE),
            api_key=os.environ.get("LIQUIDATION_API_KEY") or os.environ.get("HYPEDEXER_API_KEY"),
            amount_dollars=_decimal_or_none(os.environ.get("LIQUIDATION_MIN_NOTIONAL_USD")),
            heartbeat_timeout_s=_float_env("LIQUIDATION_HEARTBEAT_TIMEOUT_S", 60.0),
            reconnect_initial_s=_float_env("LIQUIDATION_RECONNECT_INITIAL_S", 1.0),
            reconnect_max_s=_float_env("LIQUIDATION_RECONNECT_MAX_S", 30.0),
        )

    @property
    def headers(self) -> list[tuple[str, str]]:
        """WebSocket handshake headers for authenticated collection sources."""

        if not self.api_key:
            return []
        return [("X-API-Key", self.api_key)]

    def subscription_payload(self) -> dict[str, Any]:
        """Return the source subscription payload for all liquidation events."""

        subscription: dict[str, Any] = {"type": "liquidation"}
        if self.amount_dollars is not None:
            subscription["amount_dollars"] = float(self.amount_dollars)
        return {"method": "subscribe", "subscription": subscription}


class LiquidationCollector:
    """Read-only WebSocket collector that appends normalized liquidation events."""

    def __init__(self, store: Store, config: LiquidationCollectorConfig | None = None) -> None:
        self.store = store
        self.config = config or LiquidationCollectorConfig.from_env()
        self._handlers: dict[str, list[Handler]] = {}
        self._shutdown_requested = False
        self._ws: Any | None = None
        self._last_message_ts_s: float | None = None
        self.reconnects = 0
        self.events_stored = 0
        self.last_error: str | None = None

    def register_handler(self, channel: str, handler: Handler) -> None:
        """Register passive observers for collection telemetry."""

        self._handlers.setdefault(channel, []).append(handler)

    def subscription_payload(self) -> dict[str, Any]:
        """Return the WebSocket subscription payload used by this collector."""

        return self.config.subscription_payload()

    async def run_forever(self) -> None:
        """Connect, subscribe, collect, and reconnect until stopped."""

        self._shutdown_requested = False
        while not self._shutdown_requested:
            try:
                logger.info(
                    "Connecting liquidation collector: endpoint=%s source=%s timestamp_ms=%s",
                    self.config.ws_url,
                    self.config.source,
                    _now_ms(),
                )
                async with websockets.connect(
                    self.config.ws_url,
                    extra_headers=self.config.headers or None,
                    ping_interval=20,
                    ping_timeout=20,
                ) as ws:
                    self._ws = ws
                    self._last_message_ts_s = time.monotonic()
                    self.last_error = None
                    await ws.send(json.dumps(self.subscription_payload(), sort_keys=True, default=str))
                    await self._dispatch("subscription_sent", {"subscription": self.subscription_payload()})
                    async for raw_message in ws:
                        if self._shutdown_requested:
                            break
                        await self.handle_message(raw_message)
            except asyncio.CancelledError:
                self._shutdown_requested = True
                raise
            except Exception as exc:
                self.reconnects += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "Liquidation collector disconnected: endpoint=%s source=%s retry_count=%s exception_type=%s message=%s timestamp_ms=%s",
                    self.config.ws_url,
                    self.config.source,
                    self.reconnects,
                    type(exc).__name__,
                    str(exc),
                    _now_ms(),
                )
                await self._dispatch(
                    "reconnect",
                    {
                        "attempts": self.reconnects,
                        "last_error": self.last_error,
                        "exception_type": type(exc).__name__,
                        "endpoint": self.config.ws_url,
                        "source": self.config.source,
                    },
                )
                if self._shutdown_requested:
                    break
                await asyncio.sleep(self.next_backoff_s())
            finally:
                self._ws = None

    async def run_for(self, duration_seconds: int) -> None:
        """Run collection for a bounded duration and then stop cleanly."""

        if duration_seconds <= 0:
            raise ValueError("duration_seconds must be positive")
        task = asyncio.create_task(self.run_forever())
        try:
            await asyncio.sleep(duration_seconds)
        finally:
            await self.stop()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def stop(self) -> None:
        """Request graceful shutdown and close the socket if open."""

        self._shutdown_requested = True
        if self._ws is not None:
            close = getattr(self._ws, "close", None)
            if close is not None:
                result = close()
                if isinstance(result, Awaitable):
                    await result

    async def handle_message(self, raw_message: str | bytes | dict[str, Any]) -> int:
        """Decode, normalize, and append liquidation events from one message."""

        message = _decode_message(raw_message)
        if message is None:
            return 0

        self._last_message_ts_s = time.monotonic()
        events = parse_liquidation_message(message, source=self.config.source)
        inserted = self.store.insert_liquidations(events)
        self.events_stored += inserted
        if inserted:
            await self._dispatch("liquidation", {"events": events, "inserted": inserted})
            logger.info(
                "Stored liquidation events: source=%s count=%s total=%s timestamp_ms=%s",
                self.config.source,
                inserted,
                self.events_stored,
                _now_ms(),
            )
        return inserted

    def last_message_age_s(self) -> float:
        """Seconds since the last message, or infinity before the first one."""

        if self._last_message_ts_s is None:
            return float("inf")
        return time.monotonic() - self._last_message_ts_s

    def is_healthy(self) -> bool:
        """Return True when recent messages are flowing."""

        return self.last_message_age_s() < self.config.heartbeat_timeout_s

    def next_backoff_s(self) -> float:
        """Current reconnect backoff using exponential growth capped by config."""

        attempt_index = max(self.reconnects - 1, 0)
        delay = self.config.reconnect_initial_s * (2**attempt_index)
        return min(delay, self.config.reconnect_max_s)

    async def _dispatch(self, channel: str, payload: dict[str, Any]) -> None:
        handlers = self._handlers.get(channel, ())
        for handler in handlers:
            try:
                await handler(payload)
            except Exception:
                logger.exception("Liquidation collection handler failed", extra={"channel": channel})


def parse_liquidation_message(message: dict[str, Any], *, source: str) -> list[LiquidationEvent]:
    """Parse a source message into normalized liquidation events."""

    payloads = _liquidation_payloads(message)
    events: list[LiquidationEvent] = []
    for payload in payloads:
        event = parse_liquidation_event(payload, source=source)
        if event is not None:
            events.append(event)
    return events


def parse_liquidation_event(raw: dict[str, Any], *, source: str) -> LiquidationEvent | None:
    """Parse one raw liquidation payload into the storage schema."""

    timestamp_ms = _first_timestamp_ms(raw, ("time_ms", "timestamp_ms", "ts_ms", "timestamp", "time", "T", "t"))
    price = _first_decimal(raw, ("fill_px_vwap", "price", "px", "mark_px", "markPx"))
    side = _normalize_side(_first_str(raw, ("liq_dir", "side", "dir")))
    size = _first_decimal(raw, ("size_total", "size", "sz", "qty", "quantity"))
    market = _normalize_market(_first_str(raw, ("coin", "market", "symbol", "s")))

    if timestamp_ms is None or price is None or side is None or size is None or market is None:
        logger.debug("Skipping liquidation payload with missing fields", extra={"payload": raw})
        return None
    if price <= 0 or size <= 0:
        logger.debug("Skipping liquidation payload with non-positive price or size", extra={"payload": raw})
        return None

    return LiquidationEvent(
        timestamp_ms=timestamp_ms,
        price=price,
        side=side,
        size=size,
        market=market,
        source=source,
    )


def collect_liquidations(
    *,
    duration_seconds: int | None,
    db_path: Path | str | None = None,
    config: LiquidationCollectorConfig | None = None,
) -> LiquidationCollectionReport:
    """Run the passive collector and return the latest storage report."""

    with Store(db_path) as store:
        collector = LiquidationCollector(store, config=config)
        if duration_seconds is None:
            asyncio.run(collector.run_forever())
        else:
            asyncio.run(collector.run_for(duration_seconds))
        return store.liquidation_collection_report()


def report_to_dict(report: LiquidationCollectionReport) -> dict[str, Any]:
    """Convert the collection report to JSON-friendly primitives."""

    return {
        "collection_frequency": report.collection_frequency,
        "storage_completeness": report.storage_completeness,
        "estimated_days_collected": report.estimated_days_collected,
        "readiness_for_future_liquidation_cluster_analysis": report.ready_for_cluster_analysis,
        "row_count": report.row_count,
        "first_timestamp_ms": report.first_timestamp_ms,
        "last_timestamp_ms": report.last_timestamp_ms,
        "markets": list(report.markets),
        "sources": list(report.sources),
    }


def _liquidation_payloads(message: dict[str, Any]) -> list[dict[str, Any]]:
    if _looks_like_liquidation_event(message):
        return [message]

    message_type = str(message.get("type") or message.get("channel") or "")
    if message_type not in {"liquidation", "liquidations"}:
        return []

    data = message.get("data")
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        return [data]
    return []


def _looks_like_liquidation_event(message: dict[str, Any]) -> bool:
    return any(key in message for key in ("liq_dir", "liquidation", "liquidated_user")) and any(
        key in message for key in ("fill_px_vwap", "price", "px", "mark_px", "markPx")
    )


def _decode_message(raw_message: str | bytes | dict[str, Any]) -> dict[str, Any] | None:
    if isinstance(raw_message, dict):
        return raw_message
    try:
        text = raw_message.decode("utf-8") if isinstance(raw_message, bytes) else raw_message
        decoded = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError):
        logger.exception("Skipping invalid liquidation websocket message")
        return None
    if not isinstance(decoded, dict):
        logger.warning("Skipping non-object liquidation websocket message", extra={"payload": decoded})
        return None
    return decoded


def _first_decimal(data: dict[str, Any], keys: tuple[str, ...]) -> Decimal | None:
    for key in keys:
        if key in data:
            return _decimal_or_none(data[key])
    return None


def _first_str(data: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = data.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return None


def _first_timestamp_ms(data: dict[str, Any], keys: tuple[str, ...]) -> int | None:
    for key in keys:
        if key not in data:
            continue
        parsed = _timestamp_ms_or_none(data[key])
        if parsed is not None:
            return parsed
    return None


def _timestamp_ms_or_none(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, int | float):
        return _normalize_epoch_ms(value)

    text = str(value).strip()
    if not text:
        return None
    try:
        return _normalize_epoch_ms(Decimal(text))
    except InvalidOperation:
        pass

    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return int(parsed.timestamp() * 1000)


def _normalize_epoch_ms(value: int | float | Decimal) -> int:
    numeric = Decimal(str(value))
    if numeric < Decimal("100000000000"):
        numeric *= Decimal("1000")
    return int(numeric)


def _decimal_or_none(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _normalize_side(side: str | None) -> str | None:
    if side is None:
        return None
    normalized = side.strip().lower()
    if normalized in {"b", "buy", "bid"}:
        return "buy"
    if normalized in {"a", "s", "sell", "ask"}:
        return "sell"
    if normalized in {"long", "short"}:
        return normalized
    return normalized or None


def _normalize_market(market: str | None) -> str | None:
    if market is None:
        return None
    normalized = market.strip().upper()
    if normalized.endswith("-PERP"):
        normalized = normalized.removesuffix("-PERP")
    return normalized or None


def _float_env(name: str, default: float) -> float:
    value = os.environ.get(name)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _now_ms() -> int:
    return int(time.time() * 1000)
