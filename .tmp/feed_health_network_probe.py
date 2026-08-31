from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.data.feed import FeedConfig, WSFeed
from src.data.store import OIPoint, Store
from src.exchange.market_data import Candle, FundingPoint

DB_PATH = Path("data/hype.db")
LOG_PATH = Path("logs/feed_health_network_validation.txt")
REPORT_PATH = Path("docs/DATA_COLLECTION_RESUME_REPORT.md")
DURATION_SECONDS = 900
BASELINE_OI_MS = 1780272900003
BASELINE_FUNDING_MS = 1780272900003
BASELINE_5M_MS = 1780285200000
COMMAND = "uv run python .tmp/feed_health_network_probe.py"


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


def classify_blocker(result: dict[str, Any]) -> str | None:
    if result["websocket_connected"]:
        return None
    error_text = " ".join([str(result.get("last_exception") or ""), *[str(item) for item in result["errors"]]])
    if "WinError 10013" in error_text:
        return "Windows socket policy/firewall/antivirus blocked outbound REST/HTTPS socket creation."
    if "WinError 5" in error_text or "Access is denied" in error_text:
        return "Windows permission/security policy blocked outbound WebSocket creation."
    if error_text.strip():
        return "WebSocket did not connect; see captured exception."
    return "WebSocket did not connect and no exception was surfaced."


async def run_probe() -> dict[str, Any]:
    result: dict[str, Any] = {
        "command": COMMAND,
        "duration_seconds": DURATION_SECONDS,
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "completed_at_utc": None,
        "websocket_connected": False,
        "subscription_confirmed": False,
        "ws_active_asset_ctx_received": False,
        "hype_oi_received": False,
        "hype_funding_received": False,
        "candle_5m_received": False,
        "event_counts": {},
        "errors": [],
        "last_exception": None,
        "before": {},
        "after": {},
        "new_oi_rows": 0,
        "new_funding_rows": 0,
        "new_5m_candle_rows": 0,
        "root_cause_if_blocked": None,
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
            inc("RECONNECT")
            result["last_exception"] = payload.get("last_error")

        feed.register_handler("subscription_confirmed", on_subscription_confirmed)
        feed.register_handler("trade", on_trade)
        feed.register_handler("funding", on_funding)
        feed.register_handler("open_interest", on_open_interest)
        feed.register_handler("candle_close", on_candle)
        feed.register_handler("reconnect", on_reconnect)

        task = asyncio.create_task(feed.run_forever(["trades", "activeAssetCtx", "candle"]))
        deadline = time.monotonic() + DURATION_SECONDS
        try:
            while time.monotonic() < deadline:
                if feed.reconnect_state.socket_open:
                    result["websocket_connected"] = True
                await asyncio.sleep(1)
        except Exception as exc:
            result["errors"].append(f"{type(exc).__name__}: {exc}")
            result["last_exception"] = f"{type(exc).__name__}: {exc}"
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

    result["completed_at_utc"] = datetime.now(timezone.utc).isoformat()
    result["root_cause_if_blocked"] = classify_blocker(result)
    return result


def write_outputs(result: dict[str, Any]) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)

    log_lines = [
        "Feed health network validation",
        f"Generated at UTC: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        "",
        "Scope guard:",
        "- Read-only feed validation only.",
        "- No strategy changes.",
        "- No trade signals created.",
        "- No risk changes.",
        "- Trading not enabled and no orders placed.",
        "- OI OOS analysis not run.",
        "",
        f"Command: {result['command']}",
        f"Duration seconds: {result['duration_seconds']}",
        "",
        json.dumps(result, indent=2, sort_keys=True, default=str),
    ]
    LOG_PATH.write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    report = [
        "# Data Collection Resume Report",
        "",
        "Scope: read-only feed health validation only. No strategy changes, signals, risk changes, trading enablement, orders, or OI OOS analysis.",
        "",
        "## Run",
        "",
        f"- Command: `{result['command']}`",
        f"- Started: `{result['started_at_utc']}`",
        f"- Completed: `{result['completed_at_utc']}`",
        f"- Duration seconds: `{result['duration_seconds']}`",
        "",
        "## Feed Results",
        "",
        f"- WebSocket connected: `{'YES' if result['websocket_connected'] else 'NO'}`",
        f"- Subscription confirmed: `{'YES' if result['subscription_confirmed'] else 'NO'}`",
        f"- WS_ACTIVE_ASSET_CTX received: `{'YES' if result['ws_active_asset_ctx_received'] else 'NO'}`",
        f"- HYPE OI received: `{'YES' if result['hype_oi_received'] else 'NO'}`",
        f"- HYPE funding received: `{'YES' if result['hype_funding_received'] else 'NO'}`",
        f"- 5m candles received: `{'YES' if result['candle_5m_received'] else 'NO'}`",
        f"- Event counts: `{json.dumps(result['event_counts'], sort_keys=True)}`",
        "",
        "## Database Advancement",
        "",
        f"- New OI rows after baseline: `{result['new_oi_rows']}`",
        f"- New funding rows after baseline: `{result['new_funding_rows']}`",
        f"- New 5m candle rows after baseline: `{result['new_5m_candle_rows']}`",
        f"- Latest OI timestamp before: `{iso_ms(result['before'].get('oi_ts_ms'))}`",
        f"- Latest OI timestamp after: `{iso_ms(result['after'].get('oi_ts_ms'))}`",
        f"- Latest funding timestamp before: `{iso_ms(result['before'].get('funding_ts_ms'))}`",
        f"- Latest funding timestamp after: `{iso_ms(result['after'].get('funding_ts_ms'))}`",
        f"- Latest 5m candle before: `{iso_ms(result['before'].get('candle_5m_open_ts_ms'))}`",
        f"- Latest 5m candle after: `{iso_ms(result['after'].get('candle_5m_open_ts_ms'))}`",
        "",
        "## Blocker",
        "",
        f"- Root cause if still blocked: `{result['root_cause_if_blocked'] or 'n/a'}`",
        f"- Last exception: `{result['last_exception'] or 'n/a'}`",
        f"- Errors: `{json.dumps(result['errors'], default=str)}`",
        "",
        "## Next Exact Step",
        "",
    ]
    if (
        result["websocket_connected"]
        and result["ws_active_asset_ctx_received"]
        and result["new_oi_rows"] > 0
        and result["new_funding_rows"] > 0
    ):
        report.append("Run a longer read-only collector session to accumulate enough OI/funding history before rerunning OI OOS validation.")
    else:
        report.append("Fix the outbound WebSocket/HTTPS permission block, then rerun this exact read-only feed health probe.")
    REPORT_PATH.write_text("\n".join(report) + "\n", encoding="utf-8")


def main() -> int:
    result = asyncio.run(run_probe())
    write_outputs(result)
    print(
        json.dumps(
            {
                "websocket_connected": result["websocket_connected"],
                "ws_active_asset_ctx_received": result["ws_active_asset_ctx_received"],
                "new_oi_rows": result["new_oi_rows"],
                "new_funding_rows": result["new_funding_rows"],
                "latest_oi_ts": iso_ms(result["after"].get("oi_ts_ms")),
                "latest_funding_ts": iso_ms(result["after"].get("funding_ts_ms")),
                "root_cause_if_blocked": result["root_cause_if_blocked"],
                "log_path": str(LOG_PATH),
                "report_path": str(REPORT_PATH),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
