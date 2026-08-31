"""Paper-mode dry runner with read-only market data and planned orders only."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from statistics import mean
from types import SimpleNamespace
from typing import Any

import yaml

from ..backtest.vbt_signals import build_features, classify_series, signal_snapshot
from ..data.feed import FeedConfig, WSFeed
from ..data.store import OIPoint, Store, default_db_path, initialize_database
from ..exchange.hl_client import MAINNET_API_URL, TESTNET_API_URL, HyperliquidClient
from ..exchange.market_data import (
    BookSnapshot,
    Candle,
    FundingPoint,
    MarketData,
    estimate_slippage_bps,
    top_depth_usd,
)
from ..exchange.orders import LiveOrderRefusal, OrderManager
from ..execution.engine import Engine, ExecutionRejected, RiskDecision
from ..indicators.cross_asset import CROSS_ASSET_LOOKBACK_MS
from ..policy.direction import authorize
from ..risk.caps import RiskCaps, TodayStats
from ..risk.kill_switch import KillSwitch
from ..risk.sizing import atr_position_size
from ..signals.long_signal import LongSignal
from ..signals.short_signal import ShortSignal

LOG_PATH = Path("logs/paper_dry_run.log")
SUMMARY_PATH = Path("logs/paper_dry_run_summary.md")
DEFAULT_DURATION_SECONDS = 300
MAX_DURATION_SECONDS = 6 * 60 * 60
WARMUP_CANDLES = 240
MIN_SIGNAL_CANDLES = 60
FIVE_MIN_MS = 5 * 60 * 1000
MIN_MARKET_DATA_GUARD_DURATION_SECONDS = 60 * 60
REST_FALLBACK_POLL_SECONDS = 60
REST_FALLBACK_LOOKBACK_CANDLES = WARMUP_CANDLES
NO_MARKET_DATA_EVALUATIONS = "NO_MARKET_DATA_EVALUATIONS"
MARKET_QUALITY_MISSING = "MARKET_QUALITY_MISSING"
MARKET_QUALITY_UNSAFE = "MARKET_QUALITY_UNSAFE"
KILL_SWITCH_TRIPPED = "KILL_SWITCH_TRIPPED"
DIRECTION_POLICY_REJECTED = "DIRECTION_POLICY_REJECTED"
MARKET_QUALITY_BOOK_MAX_AGE_MS = 60_000
MARKET_QUALITY_FUNDING_MAX_AGE_MS = 90 * 60 * 1000
DEFAULT_SLIPPAGE_PROBE_NOTIONAL_USD = Decimal("1000")
CONFIDENCE_SCHEMA_VERSION = "paper_signal_confidence_v1"
CHECKPOINT_SCHEMA_VERSION = "paper_run_checkpoint_v1"

logger = logging.getLogger("hype.paper")


@dataclass
class PaperRunSummary:
    """Observable dry-run result."""

    started: bool = False
    completed: bool = False
    mode: str = "mainnet"
    asset: str = "HYPE"
    duration_seconds: int = DEFAULT_DURATION_SECONDS
    market_events: int = 0
    candle_events: int = 0
    candles_by_interval: dict[str, int] = field(default_factory=dict)
    decisions_logged: int = 0
    signals_observed: int = 0
    long_signals: int = 0
    short_signals: int = 0
    rejected_signals: dict[str, int] = field(default_factory=dict)
    planned_trades: int = 0
    risk_blocks: dict[str, int] = field(default_factory=dict)
    orders_placed: int = 0
    safety_assertion_passed: bool = False
    warmup_candles: int = 0
    regimes_observed: dict[str, int] = field(default_factory=dict)
    regime_changes: int = 0
    last_regime: str | None = None
    reconnects: int = 0
    errors: list[str] = field(default_factory=list)
    confidence_scores: list[float] = field(default_factory=list)
    confidence_by_side: dict[str, list[float]] = field(default_factory=dict)
    confidence_by_regime: dict[str, list[float]] = field(default_factory=dict)
    final_confidence_scores: list[float] = field(default_factory=list)
    final_confidence_by_side: dict[str, list[float]] = field(default_factory=dict)
    final_confidence_by_regime: dict[str, list[float]] = field(default_factory=dict)
    near_miss_candidate_scores: list[float] = field(default_factory=list)
    planned_confidence_scores: list[float] = field(default_factory=list)
    checkpoint_path: Path | None = None
    checkpoint_started_at_ms: int | None = None
    checkpoint_previous: dict[str, Any] | None = None
    checkpoint_updates: int = 0
    last_journal_id: int | None = None
    feed_health: str = "starting"
    last_market_event_at: int | None = None
    last_candle_event_at: int | None = None
    last_reconnect_error: str | None = None
    ws_subscribed_confirmed: bool = False
    rest_warmup_ok: bool = False
    rest_fallback_ok: bool | None = None
    last_rest_fallback_error: str | None = None
    source_counts: dict[str, int] = field(default_factory=dict)
    last_evaluated_candle_open_ts_ms: int | None = None
    liquidation_collector_status: dict[str, Any] = field(default_factory=dict)
    market_quality: "MarketQualityState" = field(default_factory=lambda: MarketQualityState())


@dataclass(frozen=True)
class RestFallbackPollResult:
    """Outcome from one read-only REST candle fallback poll."""

    returned: int
    valid: int
    inserted: int
    evaluated: int
    last_evaluated_open_ts_ms: int | None


@dataclass(frozen=True)
class MarketQualityDecision:
    """Pre-plan market-quality gate outcome."""

    allowed: bool
    journal_reason: str | None
    missing_fields: tuple[str, ...]
    stale_fields: tuple[str, ...]
    unsafe_fields: tuple[str, ...]
    unsafe_field_details: dict[str, str]
    spread_bps: Decimal | None
    slippage_est_bps: Decimal | None
    funding: Decimal | None
    kill_switch_reasons: tuple[str, ...]
    snapshot_json: str


@dataclass
class MarketQualityState:
    """Latest read-only market-quality context observed by the paper feed."""

    book: BookSnapshot | None = None
    book_source: str | None = None
    funding: Decimal | None = None
    funding_ts_ms: int | None = None
    funding_source: str | None = None
    funding_premium: Decimal | None = None
    funding_index_price: Decimal | None = None
    open_interest: Decimal | None = None
    open_interest_ts_ms: int | None = None
    open_interest_source: str | None = None


def run(
    *,
    duration_seconds: int = DEFAULT_DURATION_SECONDS,
    mode: str = "mainnet",
    db_path: Path | str | None = None,
    log_path: Path | str = LOG_PATH,
    summary_path: Path | str = SUMMARY_PATH,
    checkpoint_path: Path | str | None = None,
    resume: bool = False,
) -> PaperRunSummary:
    """Run paper mode for a bounded duration and return a summary."""

    duration = max(1, min(int(duration_seconds), MAX_DURATION_SECONDS))
    resolved_db = default_db_path() if db_path is None else Path(db_path)
    resolved_checkpoint = None if checkpoint_path is None else Path(checkpoint_path)
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    Path(summary_path).parent.mkdir(parents=True, exist_ok=True)
    if resolved_checkpoint is not None:
        resolved_checkpoint.parent.mkdir(parents=True, exist_ok=True)

    file_handler = _configure_logging(Path(log_path))
    summary = PaperRunSummary(started=True, mode=mode, duration_seconds=duration)
    summary.checkpoint_path = resolved_checkpoint
    summary.checkpoint_started_at_ms = int(time.time() * 1000)
    summary.checkpoint_previous = _load_checkpoint(resolved_checkpoint) if resume else None
    _write_checkpoint(summary, "starting")
    try:
        initialize_database(resolved_db)
        with Store(resolved_db) as store:
            _refresh_liquidation_collector_status(store, summary)
            summary.safety_assertion_passed = assert_paper_order_safety(store)
            summary.warmup_candles = _warm_readonly_candles(store, mode, summary)
            summary.last_journal_id = store.insert_journal(
                "paper_run_start",
                "read_only_market_data_execution_planning_only",
                json.dumps(
                    {
                        "mode": mode,
                        "duration_seconds": duration,
                        "real_market_data": True,
                        "sqlite_persistence": True,
                        "live_orders_enabled": False,
                    },
                    sort_keys=True,
                ),
                ts_ms=int(time.time() * 1000),
                boot_id="paper",
            )
            _write_checkpoint(summary, "running")
            asyncio.run(_run_feed_loop(store, summary, duration, mode))
            _apply_market_data_health_guard(summary)
            _refresh_liquidation_collector_status(store, summary)
            summary.last_journal_id = store.insert_journal(
                "paper_run_complete",
                "bounded_dry_run_complete",
                json.dumps(_summary_dict(summary), sort_keys=True, default=str),
                ts_ms=int(time.time() * 1000),
                boot_id="paper",
            )
    except Exception as exc:
        logger.exception("Paper dry run failed")
        summary.errors.append(str(exc))
    finally:
        summary.completed = True
        _write_checkpoint(summary, "failed" if summary.errors else "completed")
        _write_summary(Path(summary_path), summary)
        logging.getLogger().removeHandler(file_handler)
        file_handler.close()

    return summary


def assert_paper_order_safety(store: Store | None = None) -> bool:
    """Assert that any real order call refuses in paper mode."""

    orders = OrderManager(asset="HYPE")
    checks = (
        lambda: orders.place_market("buy", Decimal("1"), "paper-safety", 10),
        lambda: orders.place_reduce_only_stop("sell", Decimal("1"), Decimal("90"), "paper-safety"),
        lambda: orders.place_tp_ladder([], "sell", Decimal("1")),
        lambda: orders.cancel(1),
        lambda: orders.cancel_all_for_asset(),
    )
    for check in checks:
        try:
            check()
        except LiveOrderRefusal:
            continue
        raise AssertionError("paper order safety assertion failed")

    if store is not None:
        store.insert_journal(
            "paper_safety_assertion",
            "live_order_methods_refuse",
            '{"orders_placed":0}',
            ts_ms=int(time.time() * 1000),
            boot_id="paper",
        )
    return True


async def _run_feed_loop(store: Store, summary: PaperRunSummary, duration_seconds: int, mode: str) -> None:
    config = FeedConfig(
        mode=mode,
        aggregate_intervals=("5m", "15m", "1h", "4h"),
        native_candle_intervals=("5m",),
    )
    feed = WSFeed(None, store, asset="HYPE", config=config)

    async def on_trade(payload: dict[str, Any]) -> None:
        summary.market_events += 1
        summary.last_market_event_at = _now_ms()
        summary.feed_health = "market_data_flowing"
        _count_source(summary, "WS_TRADE")

    async def on_candle(payload: dict[str, Any]) -> None:
        candle = payload.get("candle")
        source = str(payload.get("source") or "WS_CANDLE")
        summary.last_market_event_at = _now_ms()
        _count_source(summary, source)
        interval = str(getattr(candle, "interval", "unknown"))
        summary.candles_by_interval[interval] = summary.candles_by_interval.get(interval, 0) + 1
        if getattr(candle, "interval", None) != "5m":
            return
        if not _record_candle_evaluation(summary, candle, source):
            return
        _evaluate_latest_candle(store, summary, source=source)

    async def on_book(payload: dict[str, Any]) -> None:
        book = payload.get("book")
        if not isinstance(book, BookSnapshot):
            return
        summary.last_market_event_at = _now_ms()
        summary.market_quality.book = book
        summary.market_quality.book_source = "WS_L2_BOOK"
        _count_source(summary, "WS_L2_BOOK")

    async def on_funding(payload: dict[str, Any]) -> None:
        funding = payload.get("funding")
        if not isinstance(funding, FundingPoint):
            return
        summary.last_market_event_at = _now_ms()
        summary.market_quality.funding = funding.rate
        summary.market_quality.funding_ts_ms = funding.ts_ms
        summary.market_quality.funding_source = funding.source or "HL_WS_ACTIVE_ASSET_CTX"
        summary.market_quality.funding_premium = funding.premium
        summary.market_quality.funding_index_price = funding.index_price
        _count_source(summary, "WS_ACTIVE_ASSET_CTX")

    async def on_open_interest(payload: dict[str, Any]) -> None:
        point = payload.get("open_interest")
        if not isinstance(point, OIPoint):
            return
        summary.last_market_event_at = _now_ms()
        summary.market_quality.open_interest = point.oi
        summary.market_quality.open_interest_ts_ms = point.ts_ms
        summary.market_quality.open_interest_source = point.source or "HL_WS_ACTIVE_ASSET_CTX"
        _count_source(summary, "WS_ACTIVE_ASSET_CTX")

    async def on_reconnect(payload: dict[str, Any]) -> None:
        summary.reconnects += 1
        summary.feed_health = "reconnecting"
        summary.last_reconnect_error = _string_or_none(payload.get("last_error"))
        retry_count = int(payload.get("attempts") or summary.reconnects)
        timestamp_ms = _now_ms()
        logger.warning(
            "Paper feed reconnect observed: retry_count=%s exception_type=%s message=%s timestamp_ms=%s",
            retry_count,
            payload.get("exception_type") or "unknown",
            summary.last_reconnect_error or "",
            timestamp_ms,
            extra=payload,
        )

    async def on_subscription_confirmed(payload: dict[str, Any]) -> None:
        summary.ws_subscribed_confirmed = True
        summary.feed_health = "ws_subscribed"
        _count_source(summary, "WS_SUBSCRIPTION_CONFIRMED")

    feed.register_handler("trade", on_trade)
    feed.register_handler("book", on_book)
    feed.register_handler("funding", on_funding)
    feed.register_handler("open_interest", on_open_interest)
    feed.register_handler("candle_close", on_candle)
    feed.register_handler("reconnect", on_reconnect)
    feed.register_handler("subscription_confirmed", on_subscription_confirmed)

    logger.info("Starting paper read-only feed", extra={"mode": mode, "duration_seconds": duration_seconds})
    channels = ["trades", "l2Book", "activeAssetCtx", "candle"]
    feed_task = asyncio.create_task(feed.run_forever(channels))
    fallback_task = asyncio.create_task(
        _rest_candle_fallback_loop(store, summary, duration_seconds, mode),
    )
    try:
        await asyncio.sleep(duration_seconds)
        logger.info("Paper dry run duration reached")
    except Exception as exc:
        logger.exception("Paper feed loop error")
        summary.errors.append(str(exc))
    finally:
        await feed.stop()
        fallback_task.cancel()
        feed_task.cancel()
        results = await asyncio.gather(feed_task, fallback_task, return_exceptions=True)
        _handle_market_data_task_result(
            summary,
            "websocket",
            results[0],
            endpoint=feed.ws_url,
            asset="HYPE",
            timeframe="stream",
        )
        _handle_market_data_task_result(
            summary,
            "REST_FALLBACK",
            results[1],
            endpoint=_rest_endpoint_for_mode(mode),
            asset="HYPE",
            timeframe="5m",
        )
        summary.feed_health = "healthy" if summary.candle_events else summary.feed_health


async def _rest_candle_fallback_loop(
    store: Store,
    summary: PaperRunSummary,
    duration_seconds: int,
    mode: str,
) -> None:
    """Poll read-only REST candles as a backup when websocket candles are unavailable."""

    endpoint = _rest_endpoint_for_mode(mode)
    try:
        client = HyperliquidClient(mode=mode)
        endpoint = client.base_url
        market_data = MarketData(client)
    except Exception as exc:
        _record_rest_fallback_failure(
            summary,
            exc,
            endpoint=endpoint,
            asset="HYPE",
            timeframe="5m",
            retry_count=0,
        )
        return

    last_evaluated_open_ts_ms = _initial_rest_fallback_cursor(store)
    deadline = time.monotonic() + duration_seconds
    poll_count = 0

    while time.monotonic() < deadline:
        poll_count += 1
        start_ms, end_ms = _rest_fallback_window(store)
        timestamp_ms = _now_ms()
        logger.info(
            "REST candle fallback poll start: endpoint=%s channel=%s retry_count=%s timestamp_ms=%s start_ms=%s end_ms=%s",
            client.base_url,
            "REST:candles_snapshot",
            poll_count - 1,
            timestamp_ms,
            start_ms,
            end_ms,
        )
        try:
            candles = await asyncio.to_thread(market_data.candles, "HYPE", "5m", start_ms, end_ms)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _record_rest_fallback_failure(
                summary,
                exc,
                endpoint=client.base_url,
                asset="HYPE",
                timeframe="5m",
                retry_count=poll_count - 1,
            )
        else:
            result = _record_rest_fallback_candles(
                store,
                summary,
                candles,
                last_evaluated_open_ts_ms,
                now_ms=end_ms,
                endpoint=client.base_url,
                asset="HYPE",
                timeframe="5m",
            )
            last_evaluated_open_ts_ms = result.last_evaluated_open_ts_ms
            summary.rest_fallback_ok = result.valid > 0
            logger.info(
                "REST candle fallback poll complete: endpoint=%s channel=%s retry_count=%s timestamp_ms=%s returned=%s valid=%s inserted=%s evaluated=%s",
                client.base_url,
                "REST:candles_snapshot",
                poll_count - 1,
                _now_ms(),
                result.returned,
                result.valid,
                result.inserted,
                result.evaluated,
            )

        await asyncio.sleep(min(REST_FALLBACK_POLL_SECONDS, max(0.0, deadline - time.monotonic())))


def _initial_rest_fallback_cursor(store: Store) -> int | None:
    latest = store.query_last_candle("HYPE", "5m")
    return None if latest is None else latest.open_ts_ms


def _rest_fallback_window(store: Store) -> tuple[int, int]:
    now_ms = _now_ms()
    latest = store.query_last_candle("HYPE", "5m")
    if latest is None:
        return max(0, now_ms - (REST_FALLBACK_LOOKBACK_CANDLES * FIVE_MIN_MS)), now_ms
    return max(0, latest.open_ts_ms - (2 * FIVE_MIN_MS)), now_ms


def _record_rest_fallback_candles(
    store: Store,
    summary: PaperRunSummary,
    candles: Any,
    last_evaluated_open_ts_ms: int | None,
    *,
    now_ms: int,
    endpoint: str = "unknown",
    asset: str = "HYPE",
    timeframe: str = "5m",
) -> RestFallbackPollResult:
    returned, valid_candles = _validate_rest_candle_response(
        candles,
        endpoint=endpoint,
        asset=asset,
        timeframe=timeframe,
        context="REST candle fallback",
    )
    inserted = store.insert_candles(valid_candles)
    if returned:
        _count_source(summary, "REST_FALLBACK_RETURNED", returned)
    if inserted:
        _count_source(summary, "REST_FALLBACK_INSERTED", inserted)

    closed = sorted(
        (
            candle
            for candle in valid_candles
            if getattr(candle, "asset", None) == "HYPE"
            and getattr(candle, "interval", None) == "5m"
            and int(getattr(candle, "open_ts_ms", 0)) + FIVE_MIN_MS <= now_ms
        ),
        key=lambda candle: int(getattr(candle, "open_ts_ms")),
    )
    candidates = (
        closed[-1:]
        if last_evaluated_open_ts_ms is None
        else [candle for candle in closed if int(getattr(candle, "open_ts_ms")) > last_evaluated_open_ts_ms][
            -1:
        ]
    )
    if not candidates:
        return RestFallbackPollResult(returned, len(valid_candles), inserted, 0, last_evaluated_open_ts_ms)

    candle = candidates[0]
    if not _record_candle_evaluation(summary, candle, "REST_FALLBACK"):
        return RestFallbackPollResult(
            returned, len(valid_candles), inserted, 0, summary.last_evaluated_candle_open_ts_ms
        )
    _count_source(summary, "REST_FALLBACK")

    _evaluate_latest_candle(store, summary, source="REST_FALLBACK")
    return RestFallbackPollResult(
        returned, len(valid_candles), inserted, 1, int(getattr(candle, "open_ts_ms"))
    )


def _validate_rest_candle_response(
    candles: Any,
    *,
    endpoint: str,
    asset: str,
    timeframe: str,
    context: str,
) -> tuple[int, list[Any]]:
    if candles is None:
        logger.warning(
            "%s returned no response: endpoint=%s asset=%s timeframe=%s exception_type=%s exception_message=%s",
            context,
            endpoint,
            asset,
            timeframe,
            "ValueError",
            "response is None",
        )
        return 0, []
    if not isinstance(candles, list):
        logger.warning(
            "%s returned malformed response: endpoint=%s asset=%s timeframe=%s exception_type=%s exception_message=%s",
            context,
            endpoint,
            asset,
            timeframe,
            "TypeError",
            f"expected list, got {type(candles).__name__}",
        )
        return 0, []

    valid: list[Any] = []
    for index, candle in enumerate(candles):
        error = _rest_candle_validation_error(candle, asset=asset, timeframe=timeframe)
        if error is not None:
            logger.warning(
                "%s skipped malformed candle: endpoint=%s asset=%s timeframe=%s exception_type=%s exception_message=%s index=%s",
                context,
                endpoint,
                asset,
                timeframe,
                "ValueError",
                error,
                index,
            )
            continue
        valid.append(candle)
    return len(candles), valid


def _rest_candle_validation_error(candle: Any, *, asset: str, timeframe: str) -> str | None:
    if getattr(candle, "asset", None) != asset:
        return f"asset mismatch or missing: {getattr(candle, 'asset', None)}"
    if getattr(candle, "interval", None) != timeframe:
        return f"timeframe mismatch or missing: {getattr(candle, 'interval', None)}"
    try:
        open_ts_ms = int(getattr(candle, "open_ts_ms"))
    except (AttributeError, TypeError, ValueError):
        return "open_ts_ms missing or non-integer"
    if open_ts_ms < 0:
        return "open_ts_ms is negative"
    for field_name in ("o", "h", "l", "c", "v"):
        if getattr(candle, field_name, None) is None:
            return f"{field_name} missing"
    return None


def _record_candle_evaluation(summary: PaperRunSummary, candle: Any, source: str) -> bool:
    open_ts_ms = int(getattr(candle, "open_ts_ms", 0) or 0)
    if (
        summary.last_evaluated_candle_open_ts_ms is not None
        and open_ts_ms <= summary.last_evaluated_candle_open_ts_ms
    ):
        return False

    summary.candle_events += 1
    summary.last_candle_event_at = _now_ms()
    summary.last_evaluated_candle_open_ts_ms = open_ts_ms
    summary.feed_health = "evaluating"
    _count_source(summary, f"{source}_EVALUATED")
    return True


def _evaluate_latest_candle(store: Store, summary: PaperRunSummary, *, source: str = "WS_CANDLE") -> None:
    now_ms = int(time.time() * 1000)
    candles = store.query_candles("HYPE", "5m", 0, now_ms + FIVE_MIN_MS)
    if len(candles) < MIN_SIGNAL_CANDLES:
        _journal_decision(
            store,
            summary,
            "insufficient_candles",
            {"candles": len(candles), "required": MIN_SIGNAL_CANDLES, "market_data_source": source},
        )
        return

    cfg = _load_strategy_config()
    btc_candles, eth_candles = _load_btc_eth_regime_candles(
        store, candles[0].open_ts_ms, now_ms + FIVE_MIN_MS
    )
    features = build_features(candles, cfg, btc_candles=btc_candles, eth_candles=eth_candles)
    regimes = classify_series(features, cfg)
    index = _latest_feature_regime_index(features, regimes)
    if index is None:
        return
    regime = regimes[index]
    summary.regimes_observed[regime] = summary.regimes_observed.get(regime, 0) + 1
    if summary.last_regime is not None and summary.last_regime != regime:
        summary.regime_changes += 1
    summary.last_regime = regime

    foundation_data = _foundation_data_snapshot(store, "HYPE", now_ms)
    summary.liquidation_collector_status = foundation_data["liquidation_collector_status"]
    long_snap = _apply_market_quality_to_snapshot(
        signal_snapshot(features, index, side="long"),
        summary.market_quality,
        "long",
        cfg,
    )
    long_snap = _apply_foundation_data_to_snapshot(long_snap, foundation_data)
    short_snap = _apply_market_quality_to_snapshot(
        signal_snapshot(features, index, side="short"),
        summary.market_quality,
        "short",
        cfg,
    )
    short_snap = _apply_foundation_data_to_snapshot(short_snap, foundation_data)
    long_signal = LongSignal(cfg).check(long_snap, regime)
    short_signal = ShortSignal(cfg).check(short_snap, regime)
    asset = str(long_snap.get("asset", short_snap.get("asset", "HYPE")))
    long_policy = authorize(asset, "long")
    short_extra = short_signal.extra if isinstance(short_signal.extra, dict) else {}
    short_policy = authorize(asset, "short", x_signal_active=bool(short_extra.get("x_signal_active")))
    long_fire = bool(long_signal.fire) and long_policy.allowed
    short_fire = bool(short_signal.fire) and short_policy.allowed
    selected = long_signal if long_fire else short_signal if short_fire else None

    _journal_decision(
        store,
        summary,
        "signal_evaluated",
        {
            **build_signal_evaluation_payload(regime, long_signal, short_signal, long_snap, short_snap),
            "market_data_source": source,
        },
    )

    if long_fire:
        summary.long_signals += 1
    else:
        reason = (
            f"direction_policy:{long_policy.reason}"
            if long_signal.fire and not long_policy.allowed
            else (long_signal.invalidation_reason or long_signal.reason)
        )
        _count_reason(summary.rejected_signals, f"long:{reason}")

    if short_fire:
        summary.short_signals += 1
    else:
        reason = (
            f"direction_policy:{short_policy.reason}"
            if short_signal.fire and not short_policy.allowed
            else (short_signal.invalidation_reason or short_signal.reason)
        )
        _count_reason(summary.rejected_signals, f"short:{reason}")

    if selected is None:
        return

    summary.signals_observed += 1
    _plan_trade(store, summary, selected, selected.side, regime, features, index, cfg)


def _latest_feature_regime_index(
    features: dict[str, Any], regimes: list[str] | tuple[str, ...]
) -> int | None:
    close_values = features.get("close", ())
    try:
        close_len = len(close_values)
    except TypeError:
        close_len = 0
    regimes_len = len(regimes)
    index = close_len - 1

    if close_len == 0 or regimes_len == 0 or close_len != regimes_len or index >= regimes_len:
        logger.warning(
            "FEATURE_LENGTH_MISMATCH: close_len=%s regimes_len=%s timestamp_ms=%s",
            close_len,
            regimes_len,
            _now_ms(),
        )
        return None

    return index


def _load_btc_eth_regime_candles(
    store: Store, start_ms: int, end_ms: int
) -> tuple[list[Candle], list[Candle]]:
    lookback_start = max(0, int(start_ms) - CROSS_ASSET_LOOKBACK_MS)
    btc: list[Candle] = []
    eth: list[Candle] = []
    for interval in ("1h", "4h"):
        btc.extend(store.query_candles("BTC", interval, lookback_start, end_ms))
        eth.extend(store.query_candles("ETH", interval, lookback_start, end_ms))
    return btc, eth


def _foundation_data_snapshot(store: Store, asset: str, now_ms: int) -> dict[str, Any]:
    """Read-only OI/funding context for paper snapshots; not a signal input."""

    funding = store.latest_funding(asset, now_ms)
    funding_analytics = store.funding_analytics(asset, end_ms=now_ms)
    open_interest = store.latest_open_interest(asset, now_ms)
    oi_delta = store.open_interest_delta(asset, now_ms)
    liquidation_status = _liquidation_collector_status(store, now_ms)
    return {
        "asset": asset,
        "latest_hype_oi": None if open_interest is None else open_interest.oi,
        "hype_oi_ts_ms": None if open_interest is None else open_interest.ts_ms,
        "hype_oi_source": None if open_interest is None else open_interest.source,
        "hype_oi_delta": oi_delta,
        "latest_hype_funding": None if funding is None else funding.rate,
        "hype_funding_ts_ms": None if funding is None else funding.ts_ms,
        "hype_funding_premium": None if funding is None else funding.premium,
        "hype_funding_index_price": None if funding is None else funding.index_price,
        "hype_funding_source": None if funding is None else funding.source,
        "funding_percentile": funding_analytics.percentile,
        "funding_acceleration": funding_analytics.acceleration,
        "funding_sign_flip": funding_analytics.sign_flip,
        "funding_percentile_lookback_points": funding_analytics.percentile_lookback_points,
        "funding_acceleration_lookback_points": funding_analytics.acceleration_lookback_points,
        "funding_analytics_sample_count": funding_analytics.sample_count,
        "liquidation_collector_status": liquidation_status,
    }


def _liquidation_collector_status(store: Store, now_ms: int | None = None) -> dict[str, Any]:
    """Return observation-only liquidation collection status for paper diagnostics."""

    timestamp_ms = _now_ms() if now_ms is None else now_ms
    report = store.liquidation_collection_report()
    latest_ts = report.last_timestamp_ms
    total_events = report.row_count
    collection_active = total_events > 0 and latest_ts is not None
    if report.storage_completeness != "complete":
        health = report.storage_completeness
    elif not collection_active:
        health = "complete_no_events_collected"
    elif latest_ts is not None and latest_ts > timestamp_ms + 60_000:
        health = "complete_latest_event_timestamp_in_future"
    else:
        health = "complete_collecting"
    return {
        "total_events_collected": total_events,
        "latest_event_timestamp_ms": latest_ts,
        "collection_active": "YES" if collection_active else "NO",
        "collection_health": health,
        "days_collected_estimate": report.estimated_days_collected,
        "readiness_for_future_liquidation_cluster_research": report.ready_for_cluster_analysis,
        "storage_completeness": report.storage_completeness,
        "markets": list(report.markets),
        "sources": list(report.sources),
        "usage": "observation_only_not_signal_input",
    }


def _refresh_liquidation_collector_status(
    store: Store,
    summary: PaperRunSummary,
    *,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Update summary-level liquidation diagnostics without changing trading behavior."""

    status = _liquidation_collector_status(store, now_ms)
    summary.liquidation_collector_status = status
    return status


def _apply_foundation_data_to_snapshot(
    snapshot: dict[str, Any], foundation_data: dict[str, Any]
) -> dict[str, Any]:
    """Expose persisted OI/funding data without changing trade-signal fields."""

    enriched = dict(snapshot)
    enriched.update(
        {
            "latest_hype_oi": foundation_data.get("latest_hype_oi"),
            "hype_oi_ts_ms": foundation_data.get("hype_oi_ts_ms"),
            "hype_oi_source": foundation_data.get("hype_oi_source"),
            "hype_oi_delta": foundation_data.get("hype_oi_delta"),
            "latest_hype_funding": foundation_data.get("latest_hype_funding"),
            "hype_funding_ts_ms": foundation_data.get("hype_funding_ts_ms"),
            "hype_funding_premium": foundation_data.get("hype_funding_premium"),
            "hype_funding_index_price": foundation_data.get("hype_funding_index_price"),
            "hype_funding_source": foundation_data.get("hype_funding_source"),
            "funding_percentile": foundation_data.get("funding_percentile"),
            "funding_acceleration": foundation_data.get("funding_acceleration"),
            "funding_sign_flip": foundation_data.get("funding_sign_flip"),
            "liquidation_collector_status": foundation_data.get("liquidation_collector_status"),
            "foundation_data": {
                "asset": foundation_data.get("asset"),
                "funding_percentile_lookback_points": foundation_data.get(
                    "funding_percentile_lookback_points"
                ),
                "funding_acceleration_lookback_points": foundation_data.get(
                    "funding_acceleration_lookback_points"
                ),
                "funding_analytics_sample_count": foundation_data.get("funding_analytics_sample_count"),
                "liquidation_collector_status": foundation_data.get("liquidation_collector_status"),
                "usage": "observation_only_not_signal_input",
            },
        }
    )
    return enriched


def _apply_market_quality_to_snapshot(
    snapshot: dict[str, Any],
    market_quality: MarketQualityState,
    side: str,
    cfg: dict[str, Any],
    *,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Enrich a signal snapshot with read-only market quality data.

    Planned size is not known when signals are evaluated, so slippage uses a
    quote-notional probe. Configure execution.market_quality_probe_notional_usd
    to override the conservative paper default of $1,000.
    """

    enriched = dict(snapshot)
    timestamp_ms = _now_ms() if now_ms is None else now_ms
    probe_notional = _cfg_decimal(
        cfg,
        ("execution", "market_quality_probe_notional_usd"),
        DEFAULT_SLIPPAGE_PROBE_NOTIONAL_USD,
    )
    book_max_age_ms = _int_or_default(
        _cfg_value(cfg, ("execution", "market_quality_book_max_age_ms"), MARKET_QUALITY_BOOK_MAX_AGE_MS),
        MARKET_QUALITY_BOOK_MAX_AGE_MS,
    )
    funding_max_age_ms = _int_or_default(
        _cfg_value(
            cfg, ("execution", "market_quality_funding_max_age_ms"), MARKET_QUALITY_FUNDING_MAX_AGE_MS
        ),
        MARKET_QUALITY_FUNDING_MAX_AGE_MS,
    )

    metadata: dict[str, Any] = {
        "snapshot_ts_ms": timestamp_ms,
        "book_source": market_quality.book_source,
        "funding_source": market_quality.funding_source,
        "book_ts_ms": None,
        "funding_ts_ms": market_quality.funding_ts_ms,
        "book_age_ms": None,
        "funding_age_ms": None,
        "max_book_age_ms": book_max_age_ms,
        "max_funding_age_ms": funding_max_age_ms,
        "slippage_probe_notional_usd": str(probe_notional),
        "slippage_estimation": "l2_depth_quote_notional_probe",
        "missing_fields": [],
        "stale_fields": [],
    }

    book = market_quality.book
    if book is None:
        metadata["missing_fields"].extend(
            ["spread_bps", "slippage_est_bps", "best_bid", "best_ask", "mid", "top_depth_usd"]
        )
        enriched.update(
            {
                "spread_bps": None,
                "slippage_est_bps": None,
                "best_bid": None,
                "best_ask": None,
                "mid": None,
                "top_depth_usd": None,
                "market_quality_source_ts_ms": market_quality.funding_ts_ms,
            }
        )
    else:
        book_age_ms = max(0, timestamp_ms - int(book.ts_ms))
        metadata["book_ts_ms"] = book.ts_ms
        metadata["book_age_ms"] = book_age_ms
        if book_age_ms > book_max_age_ms:
            metadata["stale_fields"].extend(
                ["spread_bps", "slippage_est_bps", "best_bid", "best_ask", "mid", "top_depth_usd"]
            )
            enriched.update(
                {
                    "spread_bps": None,
                    "slippage_est_bps": None,
                    "best_bid": None,
                    "best_ask": None,
                    "mid": None,
                    "top_depth_usd": None,
                    "market_quality_source_ts_ms": book.ts_ms,
                }
            )
        else:
            slippage = estimate_slippage_bps(book, side, probe_notional)
            top_depth = top_depth_usd(book, side=side)
            bid_depth = top_depth_usd(book, side="short")
            ask_depth = top_depth_usd(book, side="long")
            if slippage is None:
                metadata["missing_fields"].append("slippage_est_bps")
            enriched.update(
                {
                    "spread_bps": book.spread_bps,
                    "slippage_est_bps": slippage,
                    "best_bid": book.bids[0].price,
                    "best_ask": book.asks[0].price,
                    "mid": book.mid,
                    "top_depth_usd": top_depth,
                    "bid_depth_usd_top5": bid_depth,
                    "ask_depth_usd_top5": ask_depth,
                    "market_quality_source_ts_ms": book.ts_ms,
                }
            )

    if market_quality.funding is None or market_quality.funding_ts_ms is None:
        metadata["missing_fields"].append("funding")
        enriched["funding"] = None
    else:
        funding_age_ms = max(0, timestamp_ms - int(market_quality.funding_ts_ms))
        metadata["funding_age_ms"] = funding_age_ms
        if funding_age_ms > funding_max_age_ms:
            metadata["stale_fields"].append("funding")
            enriched["funding"] = None
        else:
            enriched["funding"] = market_quality.funding

    enriched["market_quality"] = metadata
    return enriched


def _market_quality_stale_fields(snapshot: dict[str, Any], cfg: dict[str, Any]) -> tuple[str, ...]:
    metadata = snapshot.get("market_quality")
    if not isinstance(metadata, dict):
        return ()

    stale_fields: list[str] = []
    for field_name in metadata.get("stale_fields", ()) or ():
        if isinstance(field_name, str) and field_name not in stale_fields:
            stale_fields.append(field_name)

    snapshot_ts_ms = _int_or_none(metadata.get("snapshot_ts_ms"))
    if snapshot_ts_ms is None:
        snapshot_ts_ms = _now_ms()
    book_max_age_ms = _int_or_default(
        _cfg_value(cfg, ("execution", "market_quality_book_max_age_ms"), metadata.get("max_book_age_ms")),
        MARKET_QUALITY_BOOK_MAX_AGE_MS,
    )
    funding_max_age_ms = _int_or_default(
        _cfg_value(
            cfg, ("execution", "market_quality_funding_max_age_ms"), metadata.get("max_funding_age_ms")
        ),
        MARKET_QUALITY_FUNDING_MAX_AGE_MS,
    )

    book_ts_ms = _int_or_none(metadata.get("book_ts_ms"))
    if book_ts_ms is not None and snapshot_ts_ms - book_ts_ms > book_max_age_ms:
        for field_name in ("spread_bps", "slippage_est_bps", "best_bid", "best_ask", "mid", "top_depth_usd"):
            if field_name not in stale_fields:
                stale_fields.append(field_name)

    funding_ts_ms = _int_or_none(metadata.get("funding_ts_ms"))
    if funding_ts_ms is not None and snapshot_ts_ms - funding_ts_ms > funding_max_age_ms:
        if "funding" not in stale_fields:
            stale_fields.append("funding")

    return tuple(stale_fields)


def _market_quality_gate(
    signal: Any,
    side: str,
    regime: str,
    cfg: dict[str, Any],
) -> MarketQualityDecision:
    snapshot_json = str(_get(signal, "snapshot_json", "{}") or "{}")
    snapshot = _json_dict(snapshot_json)
    spread_bps = _decimal_or_none(snapshot.get("spread_bps"))
    slippage_est_bps = _decimal_or_none(snapshot.get("slippage_est_bps"))
    funding = _decimal_or_none(snapshot.get("funding", snapshot.get("funding_rate")))
    stale_fields = _market_quality_stale_fields(snapshot, cfg)

    missing_fields: list[str] = []
    if spread_bps is None:
        missing_fields.append("spread_bps")
    if slippage_est_bps is None:
        missing_fields.append("slippage_est_bps")
    if side in ("long", "short") and funding is None:
        missing_fields.append("funding")
    for field_name in stale_fields:
        if field_name not in missing_fields:
            missing_fields.append(field_name)

    if missing_fields:
        return MarketQualityDecision(
            allowed=False,
            journal_reason=MARKET_QUALITY_MISSING,
            missing_fields=tuple(missing_fields),
            stale_fields=tuple(stale_fields),
            unsafe_fields=(),
            unsafe_field_details={},
            spread_bps=spread_bps,
            slippage_est_bps=slippage_est_bps,
            funding=funding,
            kill_switch_reasons=(),
            snapshot_json=snapshot_json,
        )

    max_spread = _cfg_decimal(cfg, ("filters", "spread_bps_max"), "5")
    max_slippage = _cfg_decimal(
        cfg,
        ("execution", "max_slippage_bps"),
        _cfg_value(cfg, ("filters", "slippage_est_bps_max"), "15"),
    )
    funding_long_max = _cfg_decimal(cfg, ("filters", "funding_long_max"), "0.0005")
    funding_short_min = _cfg_decimal(cfg, ("filters", "funding_short_min"), "0")
    unsafe_details: dict[str, str] = {}

    if spread_bps is not None and spread_bps > max_spread:
        unsafe_details["spread_bps"] = f"{spread_bps} > {max_spread}"
    if slippage_est_bps is not None and slippage_est_bps > max_slippage:
        unsafe_details["slippage_est_bps"] = f"{slippage_est_bps} > {max_slippage}"
    if side == "long" and funding is not None and funding > funding_long_max:
        unsafe_details["funding"] = f"{funding} > {funding_long_max}"
    if side == "short" and funding is not None and funding < funding_short_min:
        unsafe_details["funding"] = f"{funding} < {funding_short_min}"

    if unsafe_details:
        return MarketQualityDecision(
            allowed=False,
            journal_reason=MARKET_QUALITY_UNSAFE,
            missing_fields=(),
            stale_fields=(),
            unsafe_fields=tuple(unsafe_details),
            unsafe_field_details=unsafe_details,
            spread_bps=spread_bps,
            slippage_est_bps=slippage_est_bps,
            funding=funding,
            kill_switch_reasons=(),
            snapshot_json=snapshot_json,
        )

    kill_switch_reason = KillSwitch(
        {
            "spread_bps_max": max_spread,
            "slippage_est_bps_max": max_slippage,
        }
    ).any_tripped({"book": SimpleNamespace(spread_bps=spread_bps)})
    if kill_switch_reason:
        return MarketQualityDecision(
            allowed=False,
            journal_reason=KILL_SWITCH_TRIPPED,
            missing_fields=(),
            stale_fields=(),
            unsafe_fields=(),
            unsafe_field_details={},
            spread_bps=spread_bps,
            slippage_est_bps=slippage_est_bps,
            funding=funding,
            kill_switch_reasons=(str(kill_switch_reason),),
            snapshot_json=snapshot_json,
        )

    return MarketQualityDecision(
        allowed=True,
        journal_reason=None,
        missing_fields=(),
        stale_fields=(),
        unsafe_fields=(),
        unsafe_field_details={},
        spread_bps=spread_bps,
        slippage_est_bps=slippage_est_bps,
        funding=funding,
        kill_switch_reasons=(),
        snapshot_json=snapshot_json,
    )


def _market_quality_payload(
    decision: MarketQualityDecision,
    signal: Any,
    side: str | None,
    regime: str,
) -> dict[str, Any]:
    snapshot = _json_dict(decision.snapshot_json)
    side_payload = _side_confidence_payload(side, signal, snapshot) if side in ("long", "short") else None
    candidate_confidence_score = (
        float(side_payload["candidate_confidence_score"]) if side_payload is not None else 0.0
    )
    final_confidence_score = (
        float(side_payload["final_confidence_score"]) if side_payload is not None else 0.0
    )
    return {
        "event_schema": CONFIDENCE_SCHEMA_VERSION,
        "final_decision": "pre_plan_rejected",
        "signal_side": side,
        "side": side,
        "regime": regime,
        "reason": decision.journal_reason,
        "candidate_confidence_score": candidate_confidence_score,
        "final_confidence_score": final_confidence_score,
        "confidence_score": final_confidence_score,
        "missing_fields": list(decision.missing_fields),
        "stale_fields": list(decision.stale_fields),
        "unsafe_fields": list(decision.unsafe_fields),
        "unsafe_field_details": dict(decision.unsafe_field_details),
        "spread_bps": None if decision.spread_bps is None else str(decision.spread_bps),
        "slippage_est_bps": None if decision.slippage_est_bps is None else str(decision.slippage_est_bps),
        "funding": None if decision.funding is None else str(decision.funding),
        "kill_switch_reasons": list(decision.kill_switch_reasons),
        "snapshot_json": decision.snapshot_json,
        "signal_reason_codes": list(_get(signal, "reason_codes", ())),
        "orders_placed": 0,
    }


def _plan_trade(
    store: Store,
    summary: PaperRunSummary,
    signal: Any,
    side: str | None,
    regime: str,
    features: dict[str, Any],
    index: int,
    cfg: dict[str, Any],
) -> None:
    if side not in ("long", "short"):
        return

    asset = str(_get(signal, "asset", "HYPE"))
    extra = _get(signal, "extra", None) or {}
    x_signal_active = bool(extra.get("x_signal_active")) if isinstance(extra, dict) else False
    policy = authorize(asset, side, x_signal_active=x_signal_active)
    if not policy.allowed:
        _count_reason(summary.risk_blocks, f"direction_policy:{policy.reason}")
        _journal_decision(
            store,
            summary,
            DIRECTION_POLICY_REJECTED,
            {
                "reason": policy.reason,
                "asset": policy.asset,
                "side": side,
                "x_signal_active": policy.x_signal_active,
                "orders_placed": 0,
            },
        )
        return

    stats = TodayStats(
        day_pnl=Decimal("0"),
        day_loss_pct=0.0,
        week_loss_pct=0.0,
        consec_losses=0,
        trades_24h=0,
        last_entry_ts_ms=0,
        open_position=False,
    )
    allowed, reason = RiskCaps().can_open_new(
        side, Decimal("1000"), stats, now_ms=int(features["ts_ms"][index])
    )
    if not allowed:
        _count_reason(summary.risk_blocks, reason)
        _journal_decision(store, summary, "risk_rejected", {"reason": reason})
        return

    atr_value = features["atr"][index]
    if atr_value <= 0:
        _count_reason(summary.risk_blocks, "atr_unavailable")
        _journal_decision(store, summary, "risk_rejected", {"reason": "atr_unavailable"})
        return

    sizing = atr_position_size(
        equity=Decimal("1000"),
        entry_price=features["close"][index],
        atr=atr_value,
        atr_stop_mult=Decimal(str(signal.proposed_stop_atr_mult)),
        regime=regime,
        side=side,
        profit_factor=None,
        macro_event=signal.size_reduction_required,
        crash_mode=signal.crash_short,
    )
    if sizing.size <= 0:
        _count_reason(summary.risk_blocks, "size_zero")
        _journal_decision(store, summary, "risk_rejected", {"reason": "size_zero"})
        return

    market_quality = _market_quality_gate(signal, side, regime, cfg)
    if not market_quality.allowed:
        reason = market_quality.journal_reason or MARKET_QUALITY_UNSAFE
        _count_reason(summary.risk_blocks, reason)
        _journal_decision(
            store,
            summary,
            reason,
            _market_quality_payload(market_quality, signal, side, regime),
        )
        return

    risk = RiskDecision(
        approved=True,
        proposed_size=sizing.size,
        entry_price=features["close"][index],
        atr=atr_value,
        reason=sizing.mode,
        snapshot={"risk_pct": sizing.risk_pct, "orders_placed": 0},
    )
    try:
        plan = Engine(cfg=cfg).build_plan(
            signal, risk, {"entry_price": features["close"][index], "atr": atr_value}
        )
    except ExecutionRejected as exc:
        _count_reason(summary.risk_blocks, str(exc))
        _journal_decision(store, summary, "execution_plan_rejected", {"reason": str(exc)})
        return

    summary.planned_trades += 1
    store.insert_trade(
        {
            "asset": plan.asset,
            "side": plan.side,
            "entry_ts_ms": int(features["ts_ms"][index]),
            "entry_price": str(features["close"][index]),
            "entry_size": str(plan.proposed_size),
            "entry_cloid": plan.planned_entry.cloid,
            "stop_price": str(plan.stop_loss.trigger_price),
            "regime": regime,
            "risk_pct": sizing.risk_pct,
            "vol_contrib": 0.0,
            "snapshot_json": plan.signal_snapshot,
            "boot_id": "paper",
        }
    )
    _journal_decision(
        store,
        summary,
        "execution_plan_created",
        build_execution_plan_payload(plan, signal),
    )


def build_signal_evaluation_payload(
    regime: str,
    long_signal: Any,
    short_signal: Any,
    long_snapshot: dict[str, Any],
    short_snapshot: dict[str, Any],
) -> dict[str, Any]:
    """Build the paper-only signal telemetry payload persisted to the journal."""

    selected_side = (
        "long"
        if bool(_get(long_signal, "fire", False))
        else "short"
        if bool(_get(short_signal, "fire", False))
        else None
    )
    long_payload = _side_confidence_payload("long", long_signal, long_snapshot)
    short_payload = _side_confidence_payload("short", short_signal, short_snapshot)
    selected_payload = (
        long_payload if selected_side == "long" else short_payload if selected_side == "short" else None
    )
    final_confidence_score = (
        float(selected_payload["final_confidence_score"])
        if selected_payload is not None
        else max(
            float(long_payload["final_confidence_score"]), float(short_payload["final_confidence_score"])
        )
    )
    candidate_confidence_score = (
        float(selected_payload["candidate_confidence_score"])
        if selected_payload is not None
        else max(
            float(long_payload["candidate_confidence_score"]),
            float(short_payload["candidate_confidence_score"]),
        )
    )
    confidence_components = (
        selected_payload["confidence_components"]
        if selected_payload is not None
        else {"long": long_payload["confidence_components"], "short": short_payload["confidence_components"]}
    )

    return {
        "event_schema": CONFIDENCE_SCHEMA_VERSION,
        "asset": str(long_snapshot.get("asset", short_snapshot.get("asset", "HYPE"))),
        "regime": regime,
        "side": selected_side,
        "selected_side": selected_side,
        "valid_signal": selected_side is not None,
        "final_decision": "valid_signal" if selected_side is not None else "rejected",
        "candidate_confidence_score": candidate_confidence_score,
        "final_confidence_score": final_confidence_score,
        "confidence_score": final_confidence_score,
        "candidate_confidence_by_side": {
            "long": long_payload["candidate_confidence_score"],
            "short": short_payload["candidate_confidence_score"],
        },
        "final_confidence_by_side": {
            "long": long_payload["final_confidence_score"],
            "short": short_payload["final_confidence_score"],
        },
        "confidence_by_side": {
            "long": long_payload["final_confidence_score"],
            "short": short_payload["final_confidence_score"],
        },
        "confidence_components": confidence_components,
        "confidence_components_by_side": {
            "long": long_payload["confidence_components"],
            "short": short_payload["confidence_components"],
        },
        "signals": {
            "long": long_payload,
            "short": short_payload,
        },
        "long_fire": bool(_get(long_signal, "fire", False)),
        "long_reason": _signal_reason(long_signal),
        "long_reason_codes": list(_get(long_signal, "reason_codes", ())),
        "long_candidate_confidence_score": long_payload["candidate_confidence_score"],
        "long_final_confidence_score": long_payload["final_confidence_score"],
        "long_confidence_score": long_payload["final_confidence_score"],
        "short_fire": bool(_get(short_signal, "fire", False)),
        "short_reason": _signal_reason(short_signal),
        "short_reason_codes": list(_get(short_signal, "reason_codes", ())),
        "short_candidate_confidence_score": short_payload["candidate_confidence_score"],
        "short_final_confidence_score": short_payload["final_confidence_score"],
        "short_confidence_score": short_payload["final_confidence_score"],
        "rejection_reason_codes": {
            "long": list(_get(long_signal, "reason_codes", ())),
            "short": list(_get(short_signal, "reason_codes", ())),
        },
        "timeframe_stack": long_snapshot.get("timeframe_stack") or short_snapshot.get("timeframe_stack"),
        "timeframe_stack_snapshot": _timeframe_stack_snapshot(long_snapshot or short_snapshot),
    }


def build_execution_plan_payload(plan: Any, signal: Any) -> dict[str, Any]:
    """Build the paper-only execution-plan telemetry payload persisted to the journal."""

    signal_snapshot = _json_dict(_get(plan, "signal_snapshot", "{}"))
    side = str(_get(plan, "side", _get(signal, "side", "")))
    final_confidence_score = float(_get(signal, "confidence_score", 0.0) or 0.0)
    confidence_components = _confidence_components(signal, signal_snapshot, side)
    return {
        "event_schema": CONFIDENCE_SCHEMA_VERSION,
        "asset": str(_get(plan, "asset", "HYPE")),
        "side": side,
        "final_decision": "planned_trade",
        "valid_signal": True,
        "planned_trade": True,
        "candidate_confidence_score": final_confidence_score,
        "final_confidence_score": final_confidence_score,
        "confidence_score": final_confidence_score,
        "confidence_components": confidence_components,
        "reason_codes": list(_get(signal, "reason_codes", ())),
        "rejection_reason_codes": list(_get(signal, "reason_codes", ())),
        "timeframe_stack": signal_snapshot.get("timeframe_stack"),
        "timeframe_stack_snapshot": _timeframe_stack_snapshot(signal_snapshot),
        "size": str(_get(plan, "proposed_size", "")),
        "entry_type": str(_get(plan, "entry_type", "")),
        "stop": str(_get(_get(plan, "stop_loss", {}), "trigger_price", "")),
        "tp_levels": len(_get(plan, "take_profit_plan", ()) or ()),
        "orders_placed": 0,
    }


def confidence_statistics_from_payloads(payloads: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize confidence telemetry from paper journal payloads."""

    candidate_scores: list[float] = []
    candidate_by_side: dict[str, list[float]] = {}
    candidate_by_regime: dict[str, list[float]] = {}
    final_scores: list[float] = []
    final_by_side: dict[str, list[float]] = {}
    final_by_regime: dict[str, list[float]] = {}
    near_miss: list[float] = []
    planned: list[float] = []

    for payload in payloads:
        signals = payload.get("signals")
        if isinstance(signals, dict):
            for side, side_payload in signals.items():
                if not isinstance(side_payload, dict):
                    continue
                candidate_score = _float_or_none(
                    side_payload.get("candidate_confidence_score", side_payload.get("confidence_score"))
                )
                final_score = _float_or_none(
                    side_payload.get("final_confidence_score", side_payload.get("confidence_score"))
                )
                regime = str(side_payload.get("regime", payload.get("regime", "UNKNOWN")))
                if candidate_score is not None:
                    candidate_scores.append(candidate_score)
                    candidate_by_side.setdefault(str(side), []).append(candidate_score)
                    candidate_by_regime.setdefault(regime, []).append(candidate_score)
                    if side_payload.get("final_decision") == "rejected" and candidate_score >= 40.0:
                        near_miss.append(candidate_score)
                if final_score is not None:
                    final_scores.append(final_score)
                    final_by_side.setdefault(str(side), []).append(final_score)
                    final_by_regime.setdefault(regime, []).append(final_score)
            continue

        if payload.get("final_decision") == "planned_trade":
            score = _float_or_none(payload.get("final_confidence_score", payload.get("confidence_score")))
            if score is not None:
                planned.append(score)

        for side in ("long", "short"):
            candidate_score = _float_or_none(
                payload.get(f"{side}_candidate_confidence_score", payload.get(f"{side}_confidence_score"))
            )
            final_score = _float_or_none(
                payload.get(f"{side}_final_confidence_score", payload.get(f"{side}_confidence_score"))
            )
            regime = str(payload.get("regime", "UNKNOWN"))
            if candidate_score is not None:
                candidate_scores.append(candidate_score)
                candidate_by_side.setdefault(side, []).append(candidate_score)
                candidate_by_regime.setdefault(regime, []).append(candidate_score)
            if final_score is not None:
                final_scores.append(final_score)
                final_by_side.setdefault(side, []).append(final_score)
                final_by_regime.setdefault(regime, []).append(final_score)

    candidate = _confidence_group(candidate_scores, candidate_by_side, candidate_by_regime)
    final = _confidence_group(final_scores, final_by_side, final_by_regime)
    return {
        "count": candidate["count"],
        "min": candidate["min"],
        "max": candidate["max"],
        "average": candidate["average"],
        "by_side": candidate["by_side"],
        "by_regime": candidate["by_regime"],
        "candidate": candidate,
        "final": final,
        "near_miss": _near_miss_stats(near_miss),
        "planned_trades": _stats(planned),
        "planned_trade_scores": planned,
    }


def signal_statistics_report_markdown(payloads: list[dict[str, Any]]) -> str:
    """Render a compact signal statistics report from paper confidence telemetry."""

    stats = confidence_statistics_from_payloads(payloads)
    return (
        "\n".join(
            [
                "# Signal Statistics Report",
                "",
                "## Confidence Statistics",
                f"- Candidate count: {stats['candidate']['count']}",
                f"- Min candidate confidence: {_display_number(stats['candidate']['min'])}",
                f"- Max candidate confidence: {_display_number(stats['candidate']['max'])}",
                f"- Average candidate confidence: {_display_number(stats['candidate']['average'])}",
                f"- Average final confidence: {_display_number(stats['final']['average'])}",
                f"- Candidate confidence by side: {json.dumps(stats['candidate']['by_side'], sort_keys=True)}",
                f"- Final confidence by side: {json.dumps(stats['final']['by_side'], sort_keys=True)}",
                f"- Candidate confidence by regime: {json.dumps(stats['candidate']['by_regime'], sort_keys=True)}",
                f"- Near-miss candidate confidence: {json.dumps(stats['near_miss'], sort_keys=True)}",
                f"- Confidence of planned trades: {json.dumps(stats['planned_trade_scores'], sort_keys=True)}",
            ]
        )
        + "\n"
    )


def _side_confidence_payload(side: str, signal: Any, snapshot: dict[str, Any]) -> dict[str, Any]:
    fire = bool(_get(signal, "fire", False))
    final_confidence_score = float(_get(signal, "confidence_score", 0.0) or 0.0) if fire else 0.0
    confidence_components = _confidence_components(signal, snapshot, side)
    candidate_confidence_score = (
        final_confidence_score if fire else _candidate_confidence_score(signal, confidence_components)
    )
    return {
        "side": side,
        "valid_signal": fire,
        "final_decision": "valid_signal" if fire else "rejected",
        "candidate_confidence_score": candidate_confidence_score,
        "final_confidence_score": final_confidence_score,
        "confidence_score": final_confidence_score,
        "regime": str(_get(signal, "regime", snapshot.get("regime", ""))),
        "reason": _signal_reason(signal),
        "invalidation_reason": _get(signal, "invalidation_reason", None),
        "reason_codes": list(_get(signal, "reason_codes", ())),
        "rejection_reason_codes": [] if fire else list(_get(signal, "reason_codes", ())),
        "rules_passed": list(_get(signal, "rules_passed", ())),
        "rules_failed": list(_get(signal, "rules_failed", ())),
        "confidence_components": confidence_components,
        "timeframe_stack": snapshot.get("timeframe_stack"),
        "timeframe_stack_snapshot": _timeframe_stack_snapshot(snapshot),
    }


def _confidence_components(signal: Any, snapshot: dict[str, Any], side: str) -> dict[str, dict[str, Any]]:
    return {
        "regime": _component(
            _regime_component_pass(signal),
            {"regime": _get(signal, "regime", None), "side": side},
        ),
        "confirmation_15m": _component(
            _rule_component_pass(signal, "confirmation_15m", ("confirmation_15m_failed",)),
            snapshot.get("confirmation_15m"),
        ),
        "volume_confirmation": _component(
            _rule_component_pass(signal, "volume_confirmation", ("volume_confirmation_failed",)),
            {"rel_volume": snapshot.get("rel_volume")},
        ),
        "trend_alignment": _component(
            _rule_component_pass(
                signal, "trend_filter", ("trend_filter_failed", "price_below_h1_ema50_required")
            ),
            {
                "price": snapshot.get("price"),
                "h1_ema20": snapshot.get("h1_ema20"),
                "h1_ema50": snapshot.get("h1_ema50"),
            },
        ),
        "structure": _component(
            _rule_component_pass(signal, "bearish_structure", ("bearish_structure_required",)),
            {"bearish_structure": snapshot.get("bearish_structure")},
        ),
        "oi_confirmation": _component(
            _rule_component_pass(signal, "oi_confirmation", ("oi_confirmation_failed",)),
            {"oi_rising": snapshot.get("oi_rising")},
        ),
        "funding_confirmation": _component(
            _rule_component_pass(signal, "funding_ok", ("funding_too_high", "funding_not_short_friendly")),
            {"funding": snapshot.get("funding")},
        ),
    }


def _candidate_confidence_score(signal: Any, components: dict[str, dict[str, Any]]) -> float:
    passed_rules = set(_get(signal, "rules_passed", ()) or ())
    failed_rules = set(_get(signal, "rules_failed", ()) or ())
    score_inputs: list[float] = []

    rule_total = len(passed_rules) + len(failed_rules)
    if rule_total:
        score_inputs.append((len(passed_rules) / rule_total) * 100.0)

    component_scores = [
        100.0 if component.get("pass") is True else 0.0
        for component in components.values()
        if component.get("pass") is not None
    ]
    if component_scores:
        score_inputs.append(mean(component_scores))

    if not score_inputs:
        return 0.0

    score = mean(score_inputs)
    if failed_rules or _get(signal, "invalidation_reason", None):
        score = min(score, 95.0)
    return round(score, 2)


def _component(passed: bool | None, values: Any) -> dict[str, Any]:
    return {
        "pass": passed,
        "score": None if passed is None else 100.0 if passed else 0.0,
        "available": passed is not None or _has_value(values),
        "values": values,
    }


def _regime_component_pass(signal: Any) -> bool | None:
    invalidation = str(_get(signal, "invalidation_reason", "") or "")
    failed = set(_get(signal, "rules_failed", ()) or ())
    passed = set(_get(signal, "rules_passed", ()) or ())
    if invalidation in {"regime_not_long_allowed", "regime_not_short_allowed", "regime:risk_off"}:
        return False
    if "regime_allowed" in failed:
        return False
    if "regime_allowed" in passed or "strict_chop_ok" in passed or bool(_get(signal, "fire", False)):
        return True
    return None


def _rule_component_pass(signal: Any, rule: str, invalidation_reasons: tuple[str, ...]) -> bool | None:
    passed = set(_get(signal, "rules_passed", ()) or ())
    failed = set(_get(signal, "rules_failed", ()) or ())
    invalidation = str(_get(signal, "invalidation_reason", "") or "")
    reason_codes = {str(code) for code in (_get(signal, "reason_codes", ()) or ())}
    if rule in passed:
        return True
    if rule in failed or invalidation in invalidation_reasons:
        return False
    if any(f"blocked:{reason}" in reason_codes for reason in invalidation_reasons):
        return False
    return None


def _timeframe_stack_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "execution_5m": snapshot.get("execution_5m"),
        "confirmation_15m": snapshot.get("confirmation_15m"),
        "trend_1h": snapshot.get("trend_1h"),
        "regime_4h": snapshot.get("regime_4h"),
    }


def _record_confidence(summary: PaperRunSummary, reason: str, payload: dict[str, Any]) -> None:
    if reason == "signal_evaluated":
        for side, side_payload in (payload.get("signals") or {}).items():
            if not isinstance(side_payload, dict):
                continue
            candidate_score = _float_or_none(
                side_payload.get("candidate_confidence_score", side_payload.get("confidence_score"))
            )
            final_score = _float_or_none(
                side_payload.get("final_confidence_score", side_payload.get("confidence_score"))
            )
            regime = str(side_payload.get("regime", payload.get("regime", "UNKNOWN")))
            if candidate_score is not None:
                summary.confidence_scores.append(candidate_score)
                summary.confidence_by_side.setdefault(str(side), []).append(candidate_score)
                summary.confidence_by_regime.setdefault(regime, []).append(candidate_score)
                if side_payload.get("final_decision") == "rejected" and candidate_score >= 40.0:
                    summary.near_miss_candidate_scores.append(candidate_score)
            if final_score is not None:
                summary.final_confidence_scores.append(final_score)
                summary.final_confidence_by_side.setdefault(str(side), []).append(final_score)
                summary.final_confidence_by_regime.setdefault(regime, []).append(final_score)
    elif reason == "execution_plan_created":
        score = _float_or_none(payload.get("final_confidence_score", payload.get("confidence_score")))
        if score is not None:
            summary.planned_confidence_scores.append(score)


def _summary_confidence_stats(summary: PaperRunSummary) -> dict[str, Any]:
    candidate = _confidence_group(
        summary.confidence_scores, summary.confidence_by_side, summary.confidence_by_regime
    )
    final = _confidence_group(
        summary.final_confidence_scores,
        summary.final_confidence_by_side,
        summary.final_confidence_by_regime,
    )
    return {
        "count": candidate["count"],
        "min": candidate["min"],
        "max": candidate["max"],
        "average": candidate["average"],
        "by_side": candidate["by_side"],
        "by_regime": candidate["by_regime"],
        "candidate": candidate,
        "final": final,
        "near_miss": _near_miss_stats(summary.near_miss_candidate_scores),
        "planned_trades": _stats(summary.planned_confidence_scores),
        "planned_trade_scores": list(summary.planned_confidence_scores),
    }


def _confidence_group(
    scores: list[float],
    by_side: dict[str, list[float]],
    by_regime: dict[str, list[float]],
) -> dict[str, Any]:
    return {
        "count": len(scores),
        "min": min(scores) if scores else None,
        "max": max(scores) if scores else None,
        "average": mean(scores) if scores else None,
        "by_side": {side: _stats(values) for side, values in sorted(by_side.items())},
        "by_regime": {regime: _stats(values) for regime, values in sorted(by_regime.items())},
    }


def _near_miss_stats(scores: list[float]) -> dict[str, Any]:
    return {
        "count": len(scores),
        "min": min(scores) if scores else None,
        "max": max(scores) if scores else None,
        "average": mean(scores) if scores else None,
        "scores": list(scores),
    }


def _stats(values: list[float]) -> dict[str, Any]:
    return {
        "count": len(values),
        "min": min(values) if values else None,
        "max": max(values) if values else None,
        "average": mean(values) if values else None,
    }


def _display_number(value: Any) -> str:
    return "unavailable" if value is None else f"{float(value):.2f}"


def _json_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        loaded = json.loads(str(raw))
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _signal_reason(signal: Any) -> str:
    reason = _get(signal, "reason", None)
    if reason is not None:
        return str(reason)
    return "ok" if bool(_get(signal, "fire", False)) else str(_get(signal, "invalidation_reason", "blocked"))


def _float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _decimal_or_none(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception:
        return None


def _int_or_none(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _int_or_default(value: Any, default: int) -> int:
    parsed = _int_or_none(value)
    return default if parsed is None else parsed


def _cfg_value(cfg: Any, path: tuple[str, ...], default: Any) -> Any:
    current = cfg
    for part in path:
        if isinstance(current, dict):
            if part not in current:
                return default
            current = current[part]
        else:
            if not hasattr(current, part):
                return default
            current = getattr(current, part)
    return current


def _cfg_decimal(cfg: Any, path: tuple[str, ...], default: Any) -> Decimal:
    value = _cfg_value(cfg, path, default)
    try:
        return value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception:
        return Decimal(str(default))


def _has_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, dict):
        return any(item is not None for item in value.values())
    return True


def _get(source: Any, key: str, default: Any = None) -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _now_ms() -> int:
    return int(time.time() * 1000)


def _string_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text or None


def _count_source(summary: PaperRunSummary, source: str, count: int = 1) -> None:
    if count <= 0:
        return
    summary.source_counts[source] = summary.source_counts.get(source, 0) + count


def _rest_endpoint_for_mode(mode: str) -> str:
    return TESTNET_API_URL if mode == "testnet" else MAINNET_API_URL


def _record_rest_fallback_failure(
    summary: PaperRunSummary,
    exc: Exception,
    *,
    endpoint: str,
    asset: str,
    timeframe: str,
    retry_count: int,
) -> None:
    exception_type = type(exc).__name__
    exception_message = str(exc)
    summary.rest_fallback_ok = False
    summary.last_rest_fallback_error = f"{exception_type}: {exception_message}"
    logger.warning(
        "REST candle fallback unavailable: endpoint=%s asset=%s timeframe=%s exception_type=%s exception_message=%s retry_count=%s timestamp_ms=%s",
        endpoint,
        asset,
        timeframe,
        exception_type,
        exception_message,
        retry_count,
        _now_ms(),
    )


def _handle_market_data_task_result(
    summary: PaperRunSummary,
    task_name: str,
    result: object,
    *,
    endpoint: str,
    asset: str,
    timeframe: str,
) -> None:
    if isinstance(result, asyncio.CancelledError) or not isinstance(result, Exception):
        return

    if task_name == "REST_FALLBACK":
        _record_rest_fallback_failure(
            summary,
            result,
            endpoint=endpoint,
            asset=asset,
            timeframe=timeframe,
            retry_count=0,
        )
        if summary.candle_events > 0 and summary.ws_subscribed_confirmed:
            logger.warning(
                "REST fallback task failed after WebSocket market data was healthy; treating as non-fatal: endpoint=%s asset=%s timeframe=%s exception_type=%s exception_message=%s",
                endpoint,
                asset,
                timeframe,
                type(result).__name__,
                str(result),
            )
            return

    logger.error(
        "Paper market data task failed: task=%s endpoint=%s asset=%s timeframe=%s exception_type=%s exception_message=%s",
        task_name,
        endpoint,
        asset,
        timeframe,
        type(result).__name__,
        str(result),
    )
    summary.errors.append(str(result))


def _apply_market_data_health_guard(summary: PaperRunSummary) -> None:
    if summary.duration_seconds < MIN_MARKET_DATA_GUARD_DURATION_SECONDS or summary.candle_events > 0:
        return

    summary.feed_health = NO_MARKET_DATA_EVALUATIONS
    detail = (
        f"{NO_MARKET_DATA_EVALUATIONS}: duration_seconds={summary.duration_seconds} "
        f"closed_5m_evaluations={summary.candle_events} reconnect_count={summary.reconnects} "
        f"ws_subscribed_confirmed={summary.ws_subscribed_confirmed} rest_warmup_ok={summary.rest_warmup_ok} "
        f"rest_fallback_ok={summary.rest_fallback_ok} last_reconnect_error={summary.last_reconnect_error or ''} "
        f"last_rest_fallback_error={summary.last_rest_fallback_error or ''}"
    )
    if not any(error.startswith(NO_MARKET_DATA_EVALUATIONS) for error in summary.errors):
        summary.errors.append(detail)
    logger.error(
        "Paper no-data guard failed: reason=%s duration_seconds=%s closed_5m_evaluations=%s reconnect_count=%s last_reconnect_error=%s last_rest_fallback_error=%s",
        NO_MARKET_DATA_EVALUATIONS,
        summary.duration_seconds,
        summary.candle_events,
        summary.reconnects,
        summary.last_reconnect_error or "",
        summary.last_rest_fallback_error or "",
    )


def _warm_readonly_candles(store: Store, mode: str, summary: PaperRunSummary | None = None) -> int:
    """Warm the paper runner with public/read-only candle history when available."""

    client: HyperliquidClient | None = None
    endpoint = _rest_endpoint_for_mode(mode)
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - (WARMUP_CANDLES * FIVE_MIN_MS)
    try:
        client = HyperliquidClient(mode=mode)
        endpoint = client.base_url
        market_data = MarketData(client)
        logger.info(
            "Paper warmup candle request start: endpoint=%s channel=%s retry_count=0 timestamp_ms=%s asset=HYPE interval=5m start_ms=%s end_ms=%s",
            endpoint,
            "REST:candles_snapshot",
            _now_ms(),
            start_ms,
            end_ms,
        )
        candles = market_data.candles("HYPE", "5m", start_ms, end_ms)
    except Exception as exc:
        _record_warmup_unavailable(store, summary, exc, endpoint=endpoint, asset="HYPE", timeframe="5m")
        return 0

    returned, valid_candles = _validate_rest_candle_response(
        candles,
        endpoint=endpoint,
        asset="HYPE",
        timeframe="5m",
        context="REST warmup",
    )
    if not valid_candles:
        _record_warmup_unavailable(
            store,
            summary,
            ValueError(f"no valid warmup candles returned={returned}"),
            endpoint=endpoint,
            asset="HYPE",
            timeframe="5m",
        )
        return 0

    inserted = store.insert_candles(valid_candles)
    if summary is not None:
        summary.rest_warmup_ok = True
        _count_source(summary, "REST_WARMUP_RETURNED", returned)
        _count_source(summary, "REST_WARMUP_VALID", len(valid_candles))
        _count_source(summary, "REST_WARMUP_INSERTED", inserted)
    store.insert_journal(
        "paper_warmup_complete",
        "read_only_candle_history_loaded",
        json.dumps(
            {"candles_returned": returned, "candles_valid": len(valid_candles), "candles_inserted": inserted},
            sort_keys=True,
        ),
        ts_ms=int(time.time() * 1000),
        boot_id="paper",
    )
    logger.info(
        "Paper warmup candle request complete: endpoint=%s channel=%s retry_count=0 timestamp_ms=%s returned=%s valid=%s inserted=%s",
        endpoint,
        "REST:candles_snapshot",
        _now_ms(),
        returned,
        len(valid_candles),
        inserted,
    )
    return len(valid_candles)


def _record_warmup_unavailable(
    store: Store,
    summary: PaperRunSummary | None,
    exc: Exception,
    *,
    endpoint: str,
    asset: str,
    timeframe: str,
) -> None:
    exception_type = type(exc).__name__
    exception_message = str(exc)
    logger.warning(
        "Read-only warmup candles unavailable: endpoint=%s asset=%s timeframe=%s exception_type=%s exception_message=%s channel=%s retry_count=0 timestamp_ms=%s",
        endpoint,
        asset,
        timeframe,
        exception_type,
        exception_message,
        "REST:candles_snapshot",
        _now_ms(),
    )
    if summary is not None:
        summary.rest_warmup_ok = False
    store.insert_journal(
        "paper_warmup_unavailable",
        "read_only_candle_history_unavailable",
        json.dumps(
            {
                "error": exception_message,
                "exception_type": exception_type,
                "endpoint": endpoint,
                "asset": asset,
                "timeframe": timeframe,
                "channel": "REST:candles_snapshot",
                "retry_count": 0,
            },
            sort_keys=True,
        ),
        ts_ms=int(time.time() * 1000),
        boot_id="paper",
    )


def _journal_decision(store: Store, summary: PaperRunSummary, reason: str, payload: dict[str, Any]) -> None:
    summary.decisions_logged += 1
    _record_confidence(summary, reason, payload)
    summary.last_journal_id = store.insert_journal(
        "paper_decision",
        reason,
        json.dumps(payload, sort_keys=True, default=str),
        ts_ms=int(time.time() * 1000),
        boot_id="paper",
    )
    _write_checkpoint(summary, "running")
    logger.info("Paper decision: %s", reason, extra=payload)


def _write_summary(path: Path, summary: PaperRunSummary) -> None:
    confidence = _summary_confidence_stats(summary)
    lines = [
        "# Paper Dry Run Summary",
        "",
        f"- Started: {summary.started}",
        f"- Completed: {summary.completed}",
        f"- Mode: {summary.mode}",
        f"- Asset: {summary.asset}",
        f"- Duration seconds: {summary.duration_seconds}",
        f"- Warmup candles: {summary.warmup_candles}",
        f"- Market events: {summary.market_events}",
        f"- Closed 5m candle events: {summary.candle_events}",
        f"- Candles by interval: {json.dumps(summary.candles_by_interval, sort_keys=True)}",
        f"- Decisions logged: {summary.decisions_logged}",
        f"- Signals observed: {summary.signals_observed}",
        f"- Long signals: {summary.long_signals}",
        f"- Short signals: {summary.short_signals}",
        f"- Rejected signals: {json.dumps(summary.rejected_signals, sort_keys=True)}",
        f"- Planned trades observed: {summary.planned_trades}",
        f"- Risk blocks: {json.dumps(summary.risk_blocks, sort_keys=True)}",
        f"- Orders placed: {summary.orders_placed}",
        f"- Safety assertion passed: {summary.safety_assertion_passed}",
        f"- Errors: {len(summary.errors)}",
        f"- Regimes observed: {json.dumps(summary.regimes_observed, sort_keys=True)}",
        f"- Regime changes: {summary.regime_changes}",
        f"- Reconnects: {summary.reconnects}",
        f"- Feed health: {summary.feed_health}",
        f"- Last market event at: {summary.last_market_event_at}",
        f"- Last candle event at: {summary.last_candle_event_at}",
        f"- Last reconnect error: {summary.last_reconnect_error}",
        f"- WebSocket subscribed confirmed: {summary.ws_subscribed_confirmed}",
        f"- REST warmup ok: {summary.rest_warmup_ok}",
        f"- REST fallback ok: {summary.rest_fallback_ok}",
        f"- Last REST fallback error: {summary.last_rest_fallback_error}",
        f"- Source counts: {json.dumps(summary.source_counts, sort_keys=True)}",
        f"- Liquidation collector status: {json.dumps(summary.liquidation_collector_status, sort_keys=True, default=str)}",
        f"- Candidate confidence count: {confidence['candidate']['count']}",
        f"- Candidate confidence min: {_display_number(confidence['candidate']['min'])}",
        f"- Candidate confidence max: {_display_number(confidence['candidate']['max'])}",
        f"- Candidate confidence average: {_display_number(confidence['candidate']['average'])}",
        f"- Final confidence average: {_display_number(confidence['final']['average'])}",
        f"- Candidate confidence by side: {json.dumps(confidence['candidate']['by_side'], sort_keys=True)}",
        f"- Final confidence by side: {json.dumps(confidence['final']['by_side'], sort_keys=True)}",
        f"- Candidate confidence by regime: {json.dumps(confidence['candidate']['by_regime'], sort_keys=True)}",
        f"- Near-miss candidate confidence: {json.dumps(confidence['near_miss'], sort_keys=True)}",
        f"- Planned trade confidence: {json.dumps(confidence['planned_trade_scores'], sort_keys=True)}",
    ]
    if summary.errors:
        lines.append("")
        lines.append("## Errors")
        lines.extend(f"- {error}" for error in summary.errors)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _load_checkpoint(path: Path | None) -> dict[str, Any] | None:
    if path is None or not path.exists():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"event_schema": CHECKPOINT_SCHEMA_VERSION, "unreadable": True, "error": str(exc)}
    return (
        loaded if isinstance(loaded, dict) else {"event_schema": CHECKPOINT_SCHEMA_VERSION, "invalid": True}
    )


def _write_checkpoint(summary: PaperRunSummary, status: str) -> None:
    if summary.checkpoint_path is None:
        return

    summary.checkpoint_updates += 1
    now_ms = int(time.time() * 1000)
    payload = {
        "event_schema": CHECKPOINT_SCHEMA_VERSION,
        "status": status,
        "updated_at_ms": now_ms,
        "started_at_ms": summary.checkpoint_started_at_ms,
        "last_journal_id": summary.last_journal_id,
        "feed_health": summary.feed_health,
        "last_market_event_at": summary.last_market_event_at,
        "last_candle_event_at": summary.last_candle_event_at,
        "last_reconnect_error": summary.last_reconnect_error,
        "reconnect_count": summary.reconnects,
        "ws_subscribed_confirmed": summary.ws_subscribed_confirmed,
        "rest_warmup_ok": summary.rest_warmup_ok,
        "rest_fallback_ok": summary.rest_fallback_ok,
        "last_rest_fallback_error": summary.last_rest_fallback_error,
        "source_counts": dict(summary.source_counts),
        "liquidation_collector_status": dict(summary.liquidation_collector_status),
        "resume_available": status in {"starting", "running"},
        "resumed_from_checkpoint": summary.checkpoint_previous is not None,
        "previous_checkpoint": summary.checkpoint_previous,
        "summary": _summary_dict(summary),
    }
    tmp_path = summary.checkpoint_path.with_suffix(f"{summary.checkpoint_path.suffix}.tmp")
    tmp_path.write_text(json.dumps(payload, sort_keys=True, indent=2, default=str), encoding="utf-8")
    tmp_path.replace(summary.checkpoint_path)


def _configure_logging(path: Path) -> logging.Handler:
    handler = logging.FileHandler(path, mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    return handler


def _load_strategy_config() -> dict[str, Any]:
    path = Path("config/strategy.yaml")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    return loaded if isinstance(loaded, dict) else {}


def _summary_dict(summary: PaperRunSummary) -> dict[str, Any]:
    return {
        "started": summary.started,
        "completed": summary.completed,
        "mode": summary.mode,
        "asset": summary.asset,
        "duration_seconds": summary.duration_seconds,
        "market_events": summary.market_events,
        "candle_events": summary.candle_events,
        "candles_by_interval": dict(summary.candles_by_interval),
        "decisions_logged": summary.decisions_logged,
        "signals_observed": summary.signals_observed,
        "long_signals": summary.long_signals,
        "short_signals": summary.short_signals,
        "rejected_signals": dict(summary.rejected_signals),
        "planned_trades": summary.planned_trades,
        "risk_blocks": dict(summary.risk_blocks),
        "orders_placed": summary.orders_placed,
        "safety_assertion_passed": summary.safety_assertion_passed,
        "warmup_candles": summary.warmup_candles,
        "regimes_observed": dict(summary.regimes_observed),
        "regime_changes": summary.regime_changes,
        "last_regime": summary.last_regime,
        "reconnects": summary.reconnects,
        "errors": list(summary.errors),
        "confidence_statistics": _summary_confidence_stats(summary),
        "last_journal_id": summary.last_journal_id,
        "checkpoint_updates": summary.checkpoint_updates,
        "resumed_from_checkpoint": summary.checkpoint_previous is not None,
        "feed_health": summary.feed_health,
        "last_market_event_at": summary.last_market_event_at,
        "last_candle_event_at": summary.last_candle_event_at,
        "last_reconnect_error": summary.last_reconnect_error,
        "reconnect_count": summary.reconnects,
        "ws_subscribed_confirmed": summary.ws_subscribed_confirmed,
        "rest_warmup_ok": summary.rest_warmup_ok,
        "rest_fallback_ok": summary.rest_fallback_ok,
        "last_rest_fallback_error": summary.last_rest_fallback_error,
        "source_counts": dict(summary.source_counts),
        "liquidation_collector_status": dict(summary.liquidation_collector_status),
        "diagnostics": {
            "liquidation_collector_status": dict(summary.liquidation_collector_status),
        },
        "last_evaluated_candle_open_ts_ms": summary.last_evaluated_candle_open_ts_ms,
    }


def _count_reason(bucket: dict[str, int], reason: str) -> None:
    bucket[reason] = bucket.get(reason, 0) + 1


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for bounded paper dry runs."""

    parser = argparse.ArgumentParser(description="Run paper mode with read-only HYPE market data")
    parser.add_argument("--duration-seconds", type=int, default=DEFAULT_DURATION_SECONDS)
    parser.add_argument("--mode", choices=("mainnet", "testnet"), default="mainnet")
    parser.add_argument("--log-path", default=str(LOG_PATH))
    parser.add_argument("--summary-path", default=str(SUMMARY_PATH))
    parser.add_argument("--checkpoint-path", default=None)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)

    summary = run(
        duration_seconds=args.duration_seconds,
        mode=args.mode,
        log_path=Path(args.log_path),
        summary_path=Path(args.summary_path),
        checkpoint_path=None if args.checkpoint_path is None else Path(args.checkpoint_path),
        resume=args.resume,
    )
    print(
        f"Paper dry run completed: signals={summary.signals_observed}, planned={summary.planned_trades}, orders=0"
    )
    if summary.errors:
        print(f"Errors: {len(summary.errors)}")
    return 0 if not summary.errors and summary.safety_assertion_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
