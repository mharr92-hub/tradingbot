"""Read-only feed health validation for HYPE OI/funding/candle collection.

Confirms the Hyperliquid WebSocket connects, activeAssetCtx is received, and DB
timestamps advance. It is READ-ONLY with respect to trading: it never loads
wallet credentials, never places orders, and only writes market-data rows
(OI/funding/candles) that the normal feed would write.

Run with:
    uv run python scripts/feed_health_check.py --duration-seconds 660
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path

from src.data.feed import FeedConfig, WSFeed
from src.data.store import Store, default_db_path

LOG_PATH = Path("logs/feed_health_network_validation.txt")


def _iso(ms: int | None) -> str:
    if not ms:
        return "none"
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat()


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class HealthLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lines: list[str] = []

    def write(self, msg: str) -> None:
        line = f"{_now_iso()}  {msg}"
        self.lines.append(line)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def _snapshot(store: Store, asset: str) -> dict:
    f = store.latest_funding(asset)
    o = store.latest_open_interest(asset)
    c = store.query_candles(asset, "5m", 0, 9_223_372_036_854_775_807)
    return {
        "funding_latest_ms": f.ts_ms if f else None,
        "oi_latest_ms": o.ts_ms if o else None,
        "candle_latest_ms": c[-1].open_ts_ms if c else None,
        "funding_count": len(store.read_funding(asset, 0, 9_223_372_036_854_775_807)),
        "oi_count": len(store.read_open_interest(asset, 0, 9_223_372_036_854_775_807)),
        "candle_count": len(c),
    }


def _classify_block(last_error: str | None) -> str:
    if not last_error:
        return "no-error"
    e = last_error.lower()
    if "10013" in e or "permission" in e or ("access" in e and "denied" in e):
        return "firewall/antivirus or permission block (WinError 10013 family)"
    if "10061" in e or "refused" in e:
        return "connection refused (port/proxy block)"
    if "getaddrinfo" in e or "name or service" in e or "nodename" in e or "11001" in e:
        return "DNS / name resolution failure (network egress blocked)"
    if "timed out" in e or "timeout" in e:
        return "connection timeout (egress filtered/dropped)"
    if "ssl" in e or "certificate" in e:
        return "TLS/SSL negotiation failure (interception or cert block)"
    if "proxy" in e:
        return "proxy block"
    return f"unclassified ({last_error})"


async def _run(duration_s: float, db_path: Path, asset: str) -> dict:
    log = HealthLog(LOG_PATH)
    log.write(f"=== Feed health validation START asset={asset} duration_s={duration_s} ===")
    log.write(f"command: uv run python scripts/feed_health_check.py --duration-seconds {int(duration_s)}")

    store = Store(db_path)
    before = _snapshot(store, asset)
    log.write(f"baseline funding_latest={_iso(before['funding_latest_ms'])} "
              f"oi_latest={_iso(before['oi_latest_ms'])} candle_latest={_iso(before['candle_latest_ms'])}")
    log.write(f"baseline counts funding={before['funding_count']} oi={before['oi_count']} "
              f"candles={before['candle_count']}")

    config = FeedConfig.from_env(asset=asset)
    feed = WSFeed(client=None, store=store, asset=asset, config=config)
    log.write(f"resolved ws_url={feed.ws_url} channels={list(config.aggregate_intervals)} (default WS channels)")

    counters = {"funding": 0, "open_interest": 0, "candle_close": 0, "mid": 0, "reconnect": 0, "active_ctx": 0}

    async def on_funding(_payload: dict) -> None:
        counters["funding"] += 1
        counters["active_ctx"] += 1

    async def on_oi(_payload: dict) -> None:
        counters["open_interest"] += 1
        counters["active_ctx"] += 1

    async def on_candle(payload: dict) -> None:
        counters["candle_close"] += 1

    async def on_mid(_payload: dict) -> None:
        counters["mid"] += 1

    async def on_reconnect(payload: dict) -> None:
        counters["reconnect"] += 1
        log.write(f"RECONNECT attempts={payload.get('attempts')} "
                  f"exc={payload.get('exception_type')} last_error={payload.get('last_error')}")

    feed.register_handler("funding", on_funding)
    feed.register_handler("open_interest", on_oi)
    feed.register_handler("candle_close", on_candle)
    feed.register_handler("mid", on_mid)
    feed.register_handler("reconnect", on_reconnect)

    connected_ever = False
    fatal: dict | None = None
    task = asyncio.create_task(feed.run_forever())

    deadline = time.monotonic() + duration_s
    first_connect_logged = False
    try:
        while time.monotonic() < deadline:
            await asyncio.sleep(5.0)
            st = feed.reconnect_state
            if st.socket_open:
                connected_ever = True
                if not first_connect_logged:
                    log.write("WEBSOCKET CONNECTED (socket_open=True)")
                    first_connect_logged = True
            log.write(f"poll socket_open={st.socket_open} attempts={st.attempts} "
                      f"healthy={feed.is_healthy() if hasattr(feed, 'is_healthy') else 'n/a'} "
                      f"msg_age_s={round(feed.last_message_age_s(), 1) if feed.last_message_age_s() is not None else 'n/a'} "
                      f"recv funding={counters['funding']} oi={counters['open_interest']} "
                      f"candles={counters['candle_close']} mids={counters['mid']} last_error={st.last_error}")
            if task.done():
                exc = task.exception()
                if exc is not None:
                    fatal = {"type": type(exc).__name__, "message": str(exc),
                             "traceback": "".join(traceback.format_exception(exc))}
                    log.write(f"FATAL run_forever exited: {fatal['type']}: {fatal['message']}")
                break
    finally:
        await feed.stop()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task

    after = _snapshot(store, asset)
    store.close()

    last_error = feed.reconnect_state.last_error
    blocked = not connected_ever
    result = {
        "asset": asset,
        "ws_url": feed.ws_url,
        "duration_s": duration_s,
        "websocket_connected": connected_ever,
        "active_asset_ctx_received": counters["active_ctx"] > 0,
        "counters": counters,
        "before": before,
        "after": after,
        "new_oi_rows": after["oi_count"] - before["oi_count"],
        "new_funding_rows": after["funding_count"] - before["funding_count"],
        "new_candle_rows": after["candle_count"] - before["candle_count"],
        "oi_advanced": (after["oi_latest_ms"] or 0) > (before["oi_latest_ms"] or 0),
        "funding_advanced": (after["funding_latest_ms"] or 0) > (before["funding_latest_ms"] or 0),
        "candle_advanced": (after["candle_latest_ms"] or 0) > (before["candle_latest_ms"] or 0),
        "reconnect_attempts": feed.reconnect_state.attempts,
        "last_error": last_error,
        "fatal": fatal,
        "root_cause_if_blocked": _classify_block(last_error) if blocked else "n/a (connected)",
    }

    log.write(f"RESULT websocket_connected={result['websocket_connected']} "
              f"active_asset_ctx={result['active_asset_ctx_received']}")
    log.write(f"RESULT new_oi_rows={result['new_oi_rows']} new_funding_rows={result['new_funding_rows']} "
              f"new_candle_rows={result['new_candle_rows']}")
    log.write(f"RESULT oi_latest {_iso(before['oi_latest_ms'])} -> {_iso(after['oi_latest_ms'])} "
              f"(advanced={result['oi_advanced']})")
    log.write(f"RESULT funding_latest {_iso(before['funding_latest_ms'])} -> {_iso(after['funding_latest_ms'])} "
              f"(advanced={result['funding_advanced']})")
    log.write(f"RESULT candle_latest {_iso(before['candle_latest_ms'])} -> {_iso(after['candle_latest_ms'])} "
              f"(advanced={result['candle_advanced']})")
    if blocked:
        log.write(f"ROOT CAUSE (blocked): {result['root_cause_if_blocked']}")
        if fatal:
            log.write("FATAL TRACEBACK:\n" + fatal["traceback"])
    log.write("=== Feed health validation END ===")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only feed health validation")
    parser.add_argument("--duration-seconds", type=float, default=660.0)
    parser.add_argument("--db-path", default=str(default_db_path()))
    parser.add_argument("--asset", default="HYPE")
    args = parser.parse_args(argv)

    result = asyncio.run(_run(args.duration_seconds, Path(args.db_path), args.asset))
    print(json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
