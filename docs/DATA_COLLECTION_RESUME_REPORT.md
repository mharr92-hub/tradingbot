# Data Collection Resume Report

Scope: read-only feed health validation only. No strategy changes, signals, risk
changes, trading enablement, orders, or OI OOS analysis. OOS remains on hold.

Two independent read-only runs were executed (they overlapped in wall-clock time,
both writing to `data/hype.db`):

- **Run A (authoritative baseline):** `uv run python .tmp/feed_health_network_probe.py`,
  900s, 2026-06-02T03:36:58 → 03:51:59. Captured the exact reported stuck
  timestamps as its baseline.
- **Run B (corroboration):** `uv run python scripts/feed_health_check.py
  --duration-seconds 660`, 2026-06-02T03:40:33 → 03:51:37. Independent runner with
  socket-block classification instrumentation.

Both connected to `wss://api.hyperliquid.xyz/ws` with **zero reconnects and no
socket error**. There was **no Windows socket block** on this attempt.

## Outcome: collection has resumed and DB timestamps advance

### Run A — 900s (baseline captured the true stuck targets)

| Field | Value |
| --- | --- |
| WebSocket connected | **YES** |
| Subscription confirmed | YES (WS_SUBSCRIPTION_CONFIRMED=3) |
| `WS_ACTIVE_ASSET_CTX` received | **YES** (1,756) |
| HYPE OI / funding received | YES (878 / 878) |
| 5m candles received | YES (HYPE_5M_CANDLE=12; native=9, aggregation=3) |
| Trades observed | WS_TRADE=9,571 |
| New OI rows | **1,594** |
| New funding rows | **1,594** |
| New 5m candle rows | 3 |
| Errors | none |

### Run B — 660s (independent corroboration)

| Field | Value |
| --- | --- |
| WebSocket connected | **YES** (reconnect_attempts=0) |
| `WS_ACTIVE_ASSET_CTX` received | **YES** (1,288) |
| OI / funding dispatches | 644 / 644 |
| 5m candle closes | 3 |
| New OI rows | 1,275 |
| New funding rows | 1,274 |
| `last_error` / `fatal` | none / none |

### Timestamp advancement vs the reported stuck targets

| Series | Stuck target (reported) | Latest after runs | Advanced? |
| --- | --- | --- | --- |
| OI | 2026-06-01T00:15:00.003Z | **2026-06-02T03:51:58.712Z** | YES (~+27.6h) |
| Funding | 2026-06-01T00:15:00.003Z | **2026-06-02T03:51:58.712Z** | YES (~+27.6h) |
| 5m candle | 2026-06-01T03:40:00Z | **2026-06-02T03:45:00Z** | YES (~+24h) |

OI/funding advance in near-real-time (a few seconds per activeAssetCtx update;
~1,594 rows over 15 minutes in Run A, ~1,274 over 11 minutes in Run B).

## Subscriptions confirmed

| Channel / data | Status |
| --- | --- |
| WebSocket connect | OK (0 reconnects, both runs) |
| `activeAssetCtx` (WS_ACTIVE_ASSET_CTX) | OK |
| HYPE OI (from activeAssetCtx) | OK — writing, advancing |
| HYPE funding (from activeAssetCtx) | OK — writing, advancing |
| 5m candles (native + trade aggregation) | OK — advancing |

## One data gap worth flagging (not a feed-health failure)

The 5m candle series has a **historical hole** between ~`2026-06-01T03:40:00Z` and
`2026-06-02T03:35:00Z` (only ~3 new candle rows across the runs while the latest
timestamp jumped ~24h). Live aggregation/native candles are healthy and now
produce current 5m candles each boundary, but the prior outage left a gap in
stored 5m candles. OI/funding do **not** show this gap. This is a backfill item.

## Windows socket block (item 5)

Not triggered. Both runs connected cleanly (`last_error=null`, 0 reconnects).
`scripts/feed_health_check.py` is instrumented to classify a future block from
`last_error`: WinError 10013 / permission → firewall/antivirus; 10061/refused →
port/proxy; getaddrinfo / 11001 → DNS/egress; timeout → filtered egress; SSL →
TLS interception. None applied here. Full per-run logs:
`logs/feed_health_network_validation.txt`.

## Returned summary

1. WebSocket connected: **YES**
2. `WS_ACTIVE_ASSET_CTX` received: **YES** (Run A 1,756; Run B 1,288)
3. New OI rows added: **1,594** (Run A, from true baseline); +1,275 corroborated (Run B)
4. New funding rows added: **1,594** (Run A); +1,274 corroborated (Run B)
5. Latest OI timestamp: **2026-06-02T03:51:58.712Z**
6. Latest funding timestamp: **2026-06-02T03:51:58.712Z**
7. Root cause if still blocked: **N/A — not blocked.** Clean connect, 0 reconnects, no error.
8. Next exact step: Collection is healthy — no feed fix needed. Backfill the 5m
   candle gap (2026-06-01T03:40 → 2026-06-02T03:35) from the prior outage, then
   (and only then) consider OOS. OOS remains on hold per instruction; the original
   OI/funding stall is cleared.
