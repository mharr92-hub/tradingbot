from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.data.feed import FeedConfig, WSFeed
from src.data.store import OIPoint, Store
from src.exchange.market_data import Candle, FundingPoint

DB_PATH = Path("data/hype.db")
LOG_PATH = Path("logs/oi_funding_collection_session.log")
REPORT_PATH = Path("docs/OI_FUNDING_COLLECTION_SESSION.md")
COMMAND = "uv run python .tmp/oi_funding_collection_session.py"

DURATION_SECONDS = 6 * 60 * 60
PROGRESS_SECONDS = 5 * 60

BASELINE_OI_MS = 1780372318712
BASELINE_FUNDING_MS = 1780372318712
BASELINE_5M_MS = 1780371900000


def iso_ms(ts_ms: int | None) -> str:
    if ts_ms is None:
        return "n/a"
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).isoformat()


def latest_state(store: Store) -> dict[str, Any]:
    oi = store.latest_open_interest("HYPE")
    funding = store.latest_funding("HYPE")
    candle = store.query_last_candle("HYPE", "5m")
    return {
        "oi_ts_ms": None if oi is None else oi.ts_ms,
        "oi_value": None if oi is None else str(oi.oi),
        "funding_ts_ms": None if funding is None else funding.ts_ms,
        "funding_value": None if funding is None else str(funding.rate),
        "candle_5m_open_ts_ms": None if candle is None else candle.open_ts_ms,
        "candle_5m_close": None if candle is None else str(candle.c),
    }


def count_after(store: Store, table: str, ts_col: str, baseline_ms: int, extra_where: str = "") -> int:
    where = f"asset = ? AND {ts_col} > ?" + extra_where
    row = store.conn.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE {where}", ("HYPE", baseline_ms)).fetchone()
    return int(row["n"])


def labelable_1h_count(store: Store) -> int:
    rows = store.conn.execute(
        "SELECT open_ts_ms FROM candles "
        "WHERE asset = ? AND interval = ? AND open_ts_ms > ? "
        "ORDER BY open_ts_ms ASC",
        ("HYPE", "5m", BASELINE_5M_MS),
    ).fetchall()
    opens = [int(row["open_ts_ms"]) for row in rows]
    open_set = set(opens)
    return sum(1 for open_ts in opens if open_ts + 60 * 60 * 1000 in open_set)


def setup_logging() -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=LOG_PATH,
        filemode="w",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def append_log(message: str, **fields: Any) -> None:
    payload = " ".join(f"{key}={value}" for key, value in fields.items())
    logging.info("%s%s%s", message, " " if payload else "", payload)


async def run_session() -> dict[str, Any]:
    result: dict[str, Any] = {
        "command": COMMAND,
        "duration_seconds": DURATION_SECONDS,
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "completed_at_utc": None,
        "runtime_completed": False,
        "websocket_connected": False,
        "subscription_confirmed": False,
        "ws_active_asset_ctx_received": False,
        "hype_oi_received": False,
        "hype_funding_received": False,
        "candle_5m_received": False,
        "event_counts": {},
        "reconnects": 0,
        "errors": [],
        "last_exception": None,
        "before": {},
        "after": {},
        "new_oi_rows": 0,
        "new_funding_rows": 0,
        "new_5m_candle_rows": 0,
        "new_1h_labelable_anchors": 0,
        "ready_for_oos_validation": False,
    }

    with Store(DB_PATH, migrate=False) as store:
        result["before"] = latest_state(store)
        config = FeedConfig(mode="mainnet", aggregate_intervals=("5m",), native_candle_intervals=("5m",))
        feed = WSFeed(None, store, asset="HYPE", config=config)

        def inc(name: str) -> None:
            counts = result["event_counts"]
            counts[name] = int(counts.get(name, 0)) + 1

        async def on_subscription_confirmed(payload: dict[str, Any]) -> None:
            result["subscription_confirmed"] = True
            inc("WS_SUBSCRIPTION_CONFIRMED")

        async def on_trade(payload: dict[str, Any]) -> None:
            inc("WS_TRADE")

        async def on_funding(payload: dict[str, Any]) -> None:
            funding = payload.get("funding")
            if isinstance(funding, FundingPoint):
                result["ws_active_asset_ctx_received"] = True
                result["hype_funding_received"] = True
                result["last_funding_event_ts_ms"] = funding.ts_ms
                inc("WS_ACTIVE_ASSET_CTX")
                inc("HYPE_FUNDING")

        async def on_open_interest(payload: dict[str, Any]) -> None:
            point = payload.get("open_interest")
            if isinstance(point, OIPoint):
                result["ws_active_asset_ctx_received"] = True
                result["hype_oi_received"] = True
                result["last_oi_event_ts_ms"] = point.ts_ms
                inc("WS_ACTIVE_ASSET_CTX")
                inc("HYPE_OI")

        async def on_candle(payload: dict[str, Any]) -> None:
            candle = payload.get("candle")
            source = str(payload.get("source") or "WS_CANDLE")
            inc(source)
            if isinstance(candle, Candle) and candle.interval == "5m":
                result["candle_5m_received"] = True
                result["last_5m_candle_event_open_ts_ms"] = candle.open_ts_ms
                inc("HYPE_5M_CANDLE")

        async def on_reconnect(payload: dict[str, Any]) -> None:
            result["reconnects"] += 1
            inc("RECONNECT")
            result["last_exception"] = payload.get("last_error")

        feed.register_handler("subscription_confirmed", on_subscription_confirmed)
        feed.register_handler("trade", on_trade)
        feed.register_handler("funding", on_funding)
        feed.register_handler("open_interest", on_open_interest)
        feed.register_handler("candle_close", on_candle)
        feed.register_handler("reconnect", on_reconnect)

        append_log("session_start", command=COMMAND, duration_seconds=DURATION_SECONDS)
        task = asyncio.create_task(feed.run_forever(["trades", "activeAssetCtx", "candle"]))
        deadline = time.monotonic() + DURATION_SECONDS
        next_progress = time.monotonic() + PROGRESS_SECONDS
        try:
            while time.monotonic() < deadline:
                if feed.reconnect_state.socket_open:
                    result["websocket_connected"] = True
                now = time.monotonic()
                if now >= next_progress:
                    state = latest_state(store)
                    result["new_oi_rows"] = count_after(store, "open_interest", "ts_ms", BASELINE_OI_MS)
                    result["new_funding_rows"] = count_after(store, "funding", "ts_ms", BASELINE_FUNDING_MS)
                    result["new_5m_candle_rows"] = count_after(
                        store,
                        "candles",
                        "open_ts_ms",
                        BASELINE_5M_MS,
                        " AND interval = '5m'",
                    )
                    result["new_1h_labelable_anchors"] = labelable_1h_count(store)
                    append_log(
                        "progress",
                        new_oi_rows=result["new_oi_rows"],
                        new_funding_rows=result["new_funding_rows"],
                        new_5m_candle_rows=result["new_5m_candle_rows"],
                        new_1h_labelable_anchors=result["new_1h_labelable_anchors"],
                        latest_oi=iso_ms(state["oi_ts_ms"]),
                        latest_funding=iso_ms(state["funding_ts_ms"]),
                        latest_5m=iso_ms(state["candle_5m_open_ts_ms"]),
                        reconnects=result["reconnects"],
                    )
                    next_progress = now + PROGRESS_SECONDS
                await asyncio.sleep(1)
            result["runtime_completed"] = True
        except Exception as exc:
            result["errors"].append(f"{type(exc).__name__}: {exc}")
            result["last_exception"] = f"{type(exc).__name__}: {exc}"
            append_log("session_error", exception=result["last_exception"])
        finally:
            await feed.stop()
            task.cancel()
            feed_result = await asyncio.gather(task, return_exceptions=True)
            if (
                feed_result
                and isinstance(feed_result[0], Exception)
                and not isinstance(feed_result[0], asyncio.CancelledError)
            ):
                result["errors"].append(f"{type(feed_result[0]).__name__}: {feed_result[0]}")
                result["last_exception"] = f"{type(feed_result[0]).__name__}: {feed_result[0]}"

        result["after"] = latest_state(store)
        result["new_oi_rows"] = count_after(store, "open_interest", "ts_ms", BASELINE_OI_MS)
        result["new_funding_rows"] = count_after(store, "funding", "ts_ms", BASELINE_FUNDING_MS)
        result["new_5m_candle_rows"] = count_after(
            store,
            "candles",
            "open_ts_ms",
            BASELINE_5M_MS,
            " AND interval = '5m'",
        )
        result["new_1h_labelable_anchors"] = labelable_1h_count(store)

    result["completed_at_utc"] = datetime.now(timezone.utc).isoformat()
    result["ready_for_oos_validation"] = (
        result["new_5m_candle_rows"] >= 12
        and result["new_1h_labelable_anchors"] >= 1
        and (result["after"].get("oi_ts_ms") or 0) > BASELINE_OI_MS
        and (result["after"].get("funding_ts_ms") or 0) > BASELINE_FUNDING_MS
    )
    append_log(
        "session_complete",
        runtime_completed=result["runtime_completed"],
        new_oi_rows=result["new_oi_rows"],
        new_funding_rows=result["new_funding_rows"],
        new_5m_candle_rows=result["new_5m_candle_rows"],
        new_1h_labelable_anchors=result["new_1h_labelable_anchors"],
        ready_for_oos_validation=result["ready_for_oos_validation"],
        reconnects=result["reconnects"],
        errors=len(result["errors"]),
    )
    return result


def write_report(result: dict[str, Any]) -> None:
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    report = [
        "# OI/Funding Collection Session",
        "",
        "Scope: read-only OI/funding data collection only. No strategy changes, signals, risk changes, trading enablement, orders, or OI OOS validation.",
        "",
        "## Run",
        "",
        f"- Command: `{result['command']}`",
        f"- Started: `{result['started_at_utc']}`",
        f"- Completed: `{result['completed_at_utc']}`",
        f"- Duration seconds: `{result['duration_seconds']}`",
        f"- Runtime completed: `{'YES' if result['runtime_completed'] else 'NO'}`",
        "",
        "## Feed Health",
        "",
        f"- WebSocket connected: `{'YES' if result['websocket_connected'] else 'NO'}`",
        f"- Subscription confirmed: `{'YES' if result['subscription_confirmed'] else 'NO'}`",
        f"- WS_ACTIVE_ASSET_CTX received: `{'YES' if result['ws_active_asset_ctx_received'] else 'NO'}`",
        f"- HYPE OI received: `{'YES' if result['hype_oi_received'] else 'NO'}`",
        f"- HYPE funding received: `{'YES' if result['hype_funding_received'] else 'NO'}`",
        f"- 5m candles received: `{'YES' if result['candle_5m_received'] else 'NO'}`",
        f"- Reconnects: `{result['reconnects']}`",
        f"- Errors: `{json.dumps(result['errors'], default=str)}`",
        f"- Last exception: `{result['last_exception'] or 'n/a'}`",
        f"- Event counts: `{json.dumps(result['event_counts'], sort_keys=True)}`",
        "",
        "## Database Advancement",
        "",
        f"- New OI rows: `{result['new_oi_rows']}`",
        f"- New funding rows: `{result['new_funding_rows']}`",
        f"- New 5m candles: `{result['new_5m_candle_rows']}`",
        f"- New 1h-labelable anchors: `{result['new_1h_labelable_anchors']}`",
        f"- Latest OI before: `{iso_ms(result['before'].get('oi_ts_ms'))}`",
        f"- Latest OI after: `{iso_ms(result['after'].get('oi_ts_ms'))}`",
        f"- Latest funding before: `{iso_ms(result['before'].get('funding_ts_ms'))}`",
        f"- Latest funding after: `{iso_ms(result['after'].get('funding_ts_ms'))}`",
        f"- Latest 5m candle before: `{iso_ms(result['before'].get('candle_5m_open_ts_ms'))}`",
        f"- Latest 5m candle after: `{iso_ms(result['after'].get('candle_5m_open_ts_ms'))}`",
        "",
        "## Stop Condition",
        "",
        "- Required: at least 12 new 5m candles.",
        "- Required: at least 1 new 1h-labelable anchor.",
        "- Required: fresh OI/funding rows past `2026-06-02T03:51:58.712Z`.",
        "",
        f"Ready for OOS validation: **{'YES' if result['ready_for_oos_validation'] else 'NO'}**",
        "",
        "## Next Exact Step",
        "",
    ]
    if result["ready_for_oos_validation"]:
        report.append("Rerun OI divergence OOS validation on the newly advanced OI/funding/candle data without changing strategy, risk, or trading state.")
    else:
        report.append("Continue the read-only collector until the stop condition is met, then rerun this session check.")
    REPORT_PATH.write_text("\n".join(report) + "\n", encoding="utf-8")


def main() -> int:
    setup_logging()
    result = asyncio.run(run_session())
    write_report(result)
    print(
        json.dumps(
            {
                "runtime_completed": result["runtime_completed"],
                "new_oi_rows": result["new_oi_rows"],
                "new_funding_rows": result["new_funding_rows"],
                "new_5m_candles": result["new_5m_candle_rows"],
                "latest_oi_timestamp": iso_ms(result["after"].get("oi_ts_ms")),
                "latest_funding_timestamp": iso_ms(result["after"].get("funding_ts_ms")),
                "latest_5m_candle_timestamp": iso_ms(result["after"].get("candle_5m_open_ts_ms")),
                "ready_for_oos_validation": result["ready_for_oos_validation"],
                "next_exact_step": (
                    "Rerun OI divergence OOS validation on the newly advanced OI/funding/candle data without changing strategy, risk, or trading state."
                    if result["ready_for_oos_validation"]
                    else "Continue the read-only collector until the stop condition is met, then rerun this session check."
                ),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
