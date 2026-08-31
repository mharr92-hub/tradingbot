# Liquidation Data Collection

## Scope

This subsystem collects and stores liquidation events only.

It does not create signals, create entries, change strategy logic, change risk logic, place orders, or analyze liquidation clusters.

## Storage

Liquidations are stored in `liquidation_events` as append-only rows:

- `timestamp_ms`: event timestamp in UTC epoch milliseconds
- `price`: liquidation execution price as Decimal text
- `side`: source-provided liquidation side
- `size`: base size liquidated as Decimal text
- `market`: market symbol, normalized uppercase
- `source`: source label, for example `hypedexer`

The table is added by `migrations/002_liquidation_events.sql`. Store access lives in `src.data.store` through:

- `LiquidationEvent`
- `Store.insert_liquidation`
- `Store.insert_liquidations`
- `Store.read_liquidations`
- `Store.liquidation_collection_report`

## Collector

The collector lives in `src.data.liquidations` and is exposed by:

```powershell
uv run python scripts/collect_liquidations.py --duration-seconds 300
```

For the default HypeDexer source:

```powershell
$env:HYPEDEXER_API_KEY="..."
uv run python scripts/collect_liquidations.py
```

Report only, without opening a WebSocket:

```powershell
uv run python scripts/collect_liquidations.py --report-only
```

## Configuration

- `LIQUIDATION_WS_URL`: WebSocket endpoint. Default: `wss://api.hypedexer.com/ws`
- `LIQUIDATION_SOURCE`: stored source label. Default: `hypedexer`
- `LIQUIDATION_API_KEY` or `HYPEDEXER_API_KEY`: API key for sources that require `X-API-Key`
- `LIQUIDATION_MIN_NOTIONAL_USD`: optional source-side threshold. Leave unset for full collection.
- `LIQUIDATION_HEARTBEAT_TIMEOUT_S`: collector freshness threshold
- `LIQUIDATION_RECONNECT_INITIAL_S`: reconnect backoff start
- `LIQUIDATION_RECONNECT_MAX_S`: reconnect backoff cap

## Source Notes

Hyperliquid official WebSocket docs list public market streams such as trades, books, candles, and account-scoped user events. The documented liquidation object is user/fill scoped, not a public all-market liquidation feed.

The default collector target is HypeDexer because its WebSocket documentation provides an all-liquidations subscription with `type: liquidation` and event fields that map directly to timestamp, price, side, size, market, and source.

References:

- Hyperliquid WebSocket subscriptions: https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions
- HypeDexer liquidation WebSocket: https://docs.hypedexer.com/websocket/ws-liquidations

## Report Fields

`Store.liquidation_collection_report()` returns:

- `collection_frequency`: event-driven WebSocket collection. Rows are written per parsed event, not on candle close and not on a strategy clock.
- `storage_completeness`: `complete` when the required table/columns exist and stored rows have no null or blank required fields.
- `estimated_days_collected`: `(latest timestamp - earliest timestamp) / 86,400,000`.
- `readiness_for_future_liquidation_cluster_analysis`: true only when storage is complete and at least one liquidation event has been collected.

## Current Readiness

- Collection frequency: real-time/event-driven WebSocket ingestion.
- Storage completeness: schema and Store helpers are complete for the required six fields.
- Estimated days collected: `0` until the collector has stored live events.
- Future liquidation cluster analysis readiness: storage is ready; analysis should wait until the desired retention window has been collected.
