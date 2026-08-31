# Data Collection Health Report

Scope: collection-health audit only. No OI-divergence analysis, OOS validation, strategy change, risk change, trading enablement, or orders.

Generated: `2026-06-02 UTC`

## Executive Summary

OI and funding stopped because the live market-data feed stopped before it could connect or subscribe to Hyperliquid. The storage layer did not fail: when `activeAssetCtx` messages reach `WSFeed`, the code writes funding and open interest through `Store.insert_funding(...)` and `Store.insert_open_interest(...)`.

The latest failed run shows:

- WebSocket connection attempts to `wss://api.hyperliquid.xyz/ws` failed with `PermissionError: [WinError 5] Access is denied`.
- REST candle fallback to `https://api.hyperliquid.xyz/info` failed with `WinError 10013` socket denial.
- The run ended with `NO_MARKET_DATA_EVALUATIONS`.
- No visible `uv` or `python` collector process is currently running.
- Existing PID files are stale.

## Collector Status

| Collector | Running now | Last timestamp in DB | Last successful write | Errors observed |
| --- | --- | --- | --- | --- |
| OI collector | NO. No dedicated OI collector process is active; OI is collected through `WSFeed` `activeAssetCtx` in the paper/feed runner. | `2026-06-01T00:15:00.003000+00:00` | `open_interest` row at `2026-06-01T00:15:00.003000+00:00` | Later feed attempts failed before subscription: `PermissionError: [WinError 5] Access is denied`. |
| Funding collector | NO. No dedicated funding collector process is active; live funding is collected through `WSFeed` `activeAssetCtx`. Historical funding is REST backfilled separately. | `2026-06-01T00:15:00.003000+00:00` | `funding` row at `2026-06-01T00:15:00.003000+00:00` | Later feed attempts failed before subscription; REST fallback also failed with `WinError 10013`. |

## Feed Layer

| Check | Result |
| --- | --- |
| Connected? | NO in the latest run. |
| Subscription confirmed? | NO in the latest failed run (`ws_subscribed_confirmed=false`). |
| Receiving events? | NO in the latest failed run (`market_events=0`, `source_counts={}`). |
| Storing events? | NO after the failed run began; storage only occurs after messages reach handlers. |
| Reconnect attempts | `723` in the latest failed run. |
| Last feed error | `PermissionError: [WinError 5] Access is denied`. |
| Last REST fallback error | `ConnectionError ... [WinError 10013] An attempt was made to access a socket in a way forbidden by its access permissions`. |

Evidence:

- `logs/market_quality_gate_live_candidate.log` starts with REST warmup/fallback socket denial, then repeated WebSocket `PermissionError` reconnects.
- `logs/paper_checkpoint.json` final status is `failed`, with `feed_health=NO_MARKET_DATA_EVALUATIONS`, `market_events=0`, `ws_subscribed_confirmed=false`, `rest_warmup_ok=false`, and `rest_fallback_ok=false`.
- Prior checkpoint history shows a previous healthy feed window with `WS_ACTIVE_ASSET_CTX`, `WS_TRADE`, `WS_L2_BOOK`, and candle events. The later run did not reach that state.

## Database State

| Table | Latest HYPE timestamp | Latest row summary |
| --- | --- | --- |
| `open_interest` | `2026-06-01T00:15:00.003000+00:00` | `oi=22646751.8800000101`, `source=unknown` |
| `funding` | `2026-06-01T00:15:00.003000+00:00` | `rate=0.0000130261`, `source=unknown` |
| `candles` (`HYPE`, `5m`) | `2026-06-01T03:40:00+00:00` | `close=72.76`, `volume=1174.82` |

Important distinction: 5m candles extend later than OI/funding. That means candle storage/backfill had data beyond the last active-asset-context update, but the OI/funding path did not.

## Collection Path Trace

```text
Hyperliquid exchange
  |
WSFeed.run_forever(...)
  |
activeAssetCtx subscription
  |
WSFeed._handle_active_asset_ctx_message(...)
  |
Store.insert_funding(...) and Store.insert_open_interest(...)
  |
SQLite tables: funding, open_interest
  |
Offline research artifacts in data/research/*.csv
```

Where updates stopped:

```text
Hyperliquid exchange
  |
WSFeed connection/subscription  <-- STOPPED HERE
  |
activeAssetCtx handler          <-- not reached in latest failed run
  |
SQLite storage                  <-- not reached for new OI/funding rows
  |
research CSVs                   <-- offline artifacts; not auto-updated
```

## Root Cause

The root cause is feed connectivity/permission failure, not research logic and not database write logic. The latest run could not open outbound WebSocket or REST connections:

- WebSocket: `[WinError 5] Access is denied`
- REST fallback: `[WinError 10013] An attempt was made to access a socket in a way forbidden by its access permissions`

Because `activeAssetCtx` never subscribed or received messages, no new OI/funding events reached storage after `2026-06-01T00:15:00.003000+00:00`.

## Fix Required

YES.

The collection process needs to be relaunched in an environment/session where outbound HTTPS and WebSocket access to Hyperliquid is allowed. After confirming the feed subscribes successfully, verify that `open_interest` and `funding` timestamps advance beyond `2026-06-01T00:15:00.003000+00:00`.

## Next Exact Step

Start a short read-only feed health run with network access allowed, then confirm:

1. `ws_subscribed_confirmed=true`
2. `source_counts` includes `WS_ACTIVE_ASSET_CTX`
3. `open_interest.MAX(ts_ms)` advances
4. `funding.MAX(ts_ms)` advances
