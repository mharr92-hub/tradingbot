# OI/Funding Collection Session

Scope: read-only OI/funding data collection only. No strategy changes, signals, risk changes, trading enablement, orders, or OI OOS validation.

## Run

- Command: `uv run python .tmp/oi_funding_collection_session.py`
- Started: `2026-06-02T04:29:17.692414+00:00`
- Completed: `2026-06-02T10:29:18.419800+00:00`
- Duration seconds: `21600`
- Runtime completed: `YES`

## Feed Health

- WebSocket connected: `YES`
- Subscription confirmed: `YES`
- WS_ACTIVE_ASSET_CTX received: `YES`
- HYPE OI received: `YES`
- HYPE funding received: `YES`
- 5m candles received: `YES`
- Reconnects: `0`
- Errors: `[]`
- Last exception: `n/a`
- Event counts: `{"HYPE_5M_CANDLE": 322, "HYPE_FUNDING": 20998, "HYPE_OI": 20998, "WS_ACTIVE_ASSET_CTX": 41996, "WS_NATIVE_CANDLE": 250, "WS_SUBSCRIPTION_CONFIRMED": 9, "WS_TRADE": 181753, "WS_TRADE_AGGREGATION": 72}`

## Database Advancement

- New OI rows: `20996`
- New funding rows: `20996`
- New 5m candles: `72`
- New 1h-labelable anchors: `60`
- Latest OI before: `2026-06-02T03:51:58.712000+00:00`
- Latest OI after: `2026-06-02T10:29:17.272000+00:00`
- Latest funding before: `2026-06-02T03:51:58.712000+00:00`
- Latest funding after: `2026-06-02T10:29:17.272000+00:00`
- Latest 5m candle before: `2026-06-02T03:45:00+00:00`
- Latest 5m candle after: `2026-06-02T10:20:00+00:00`

## Stop Condition

- Required: at least 12 new 5m candles.
- Required: at least 1 new 1h-labelable anchor.
- Required: fresh OI/funding rows past `2026-06-02T03:51:58.712Z`.

Ready for OOS validation: **YES**

## Next Exact Step

Rerun OI divergence OOS validation on the newly advanced OI/funding/candle data without changing strategy, risk, or trading state.
