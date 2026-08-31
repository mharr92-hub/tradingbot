# Foundation Data Audit

Audit scope: verify foundation data completion after the liquidation collector.

No strategy, risk, trading, or signal changes were made for this audit.

## Summary

| Area | Status | Notes |
| --- | --- | --- |
| BTC/ETH regime | COMPLETE | Real BTC/ETH 1h and 4h candles are stored and consumed by regime features. HYPE-as-BTC proxy behavior is covered as removed. |
| OI storage | COMPLETE | HYPE open interest stores timestamp, asset, OI value, source, and snapshot JSON. |
| Funding storage | COMPLETE | HYPE funding stores timestamp, asset, rate, premium/index fields when available, source, and snapshot JSON. |
| Funding analytics | COMPLETE | Percentile, acceleration, and sign flip are implemented and tested. |
| Paper snapshot readiness | PARTIAL | Paper snapshots include BTC/ETH regime, OI, OI delta, funding, and funding analytics. Liquidation collector status is not yet included. |
| Liquidation collector | COMPLETE | Table, collector, report-only mode, and non-trading behavior are present. |

## 1. Real BTC/ETH Regime

Status: COMPLETE

Evidence:

- `data/hype.db` contains BTC 1h candles: 4320 rows.
- `data/hype.db` contains BTC 4h candles: 1080 rows.
- `data/hype.db` contains ETH 1h candles: 4320 rows.
- `data/hype.db` contains ETH 4h candles: 1080 rows.
- `src.cli.run_paper._load_btc_eth_regime_candles` loads BTC/ETH 1h and 4h candles from `candles`.
- `src.backtest.vbt_signals.build_features` passes real BTC/ETH candles into `build_cross_asset_context`.
- `src.indicators.cross_asset` computes BTC/ETH 1h and 4h trend state from closed candles.
- `tests/unit/test_btc_eth_regime.py::test_build_features_does_not_use_hype_as_btc_proxy_without_btc_eth_data` verifies that no BTC/ETH data leaves trend fields as `None` instead of using HYPE as a proxy.

## 2. HYPE OI Storage

Status: COMPLETE

Required fields:

- Timestamp: stored as `open_interest.ts_ms`.
- Asset: stored as `open_interest.asset`.
- Open interest: stored as `open_interest.oi`; `OIPoint.open_interest` aliases this value.
- Source: stored as `open_interest.source`.
- Snapshot JSON: stored as `open_interest.snapshot_json`.

Evidence:

- `migrations/003_funding_oi_context.sql` adds `source` and `snapshot_json`.
- `src.data.store.OIPoint` includes `source`, `snapshot_json`, and `open_interest`.
- `Store.insert_open_interest`, `read_open_interest`, `latest_open_interest`, and `open_interest_delta` use the expanded fields.
- `WSFeed._handle_active_asset_ctx_message` writes OI from active asset context with source `HL_WS_ACTIVE_ASSET_CTX` and raw snapshot JSON.
- `data/hype.db` contains HYPE OI rows: 105619.

## 3. HYPE Funding Storage

Status: COMPLETE

Required fields:

- Timestamp: stored as `funding.ts_ms`.
- Asset: stored as `funding.asset`.
- Funding rate: stored as `funding.rate`.
- Premium/index if available: stored as `funding.premium` and `funding.index_price`.
- Source: stored as `funding.source`.
- Snapshot JSON: stored as `funding.snapshot_json`.

Evidence:

- `migrations/003_funding_oi_context.sql` adds `premium`, `index_price`, `source`, and `snapshot_json`.
- `FundingPoint` includes `premium`, `index_price`, `source`, and `snapshot_json`.
- `Store.insert_funding`, `read_funding`, and `latest_funding` use the expanded fields.
- REST funding history stores source `HL_REST_FUNDING_HISTORY` and raw JSON.
- WebSocket active asset context stores source `HL_WS_ACTIVE_ASSET_CTX` and raw JSON.
- `data/hype.db` contains HYPE funding rows: 106119.

## 4. Funding Analytics

Status: COMPLETE

Evidence:

- `src.data.funding_analytics.calculate_funding_analytics` computes:
  - Funding percentile
  - Funding acceleration
  - Funding sign flip
- `Store.funding_analytics` exposes analytics over persisted funding rows.
- `tests/unit/test_funding_analytics.py` covers percentile, acceleration, sign flip, and zero-cross behavior.

## 5. Paper Snapshot Readiness

Status: PARTIAL

Present:

- Real BTC/ETH regime state via `btc_eth_state`.
- Latest HYPE OI.
- HYPE OI delta.
- Latest HYPE funding.
- Funding percentile.
- Funding acceleration.
- Funding sign flip.
- Observation-only usage marker: `foundation_data.usage = observation_only_not_signal_input`.

Missing:

- Liquidation collector status is not currently included in paper snapshots.

Important guardrail:

- `_apply_foundation_data_to_snapshot` exposes OI/funding context without overwriting signal fields such as `funding` or `oi_rising`.

## 6. Liquidation Collector

Status: COMPLETE

Evidence:

- `migrations/002_liquidation_events.sql` creates `liquidation_events`.
- `src.data.liquidations.LiquidationCollector` parses and stores liquidation events only.
- `src.cli.run_liquidation_collector` and `scripts/collect_liquidations.py` expose report-only mode.
- `uv run python scripts/collect_liquidations.py --report-only` exits 0.
- Report-only output shows storage completeness `complete` and zero stored rows.
- Search of liquidation collector files found no order manager, engine, strategy, risk, or signal imports.

## Runtime Data Snapshot

From `data/hype.db`:

- Schema migrations applied: 1, 2, 3.
- `liquidation_events` exists.
- `liquidation_events` row count: 0.
- BTC/ETH candle counts:
  - BTC 1h: 4320
  - BTC 4h: 1080
  - ETH 1h: 4320
  - ETH 4h: 1080
- HYPE funding rows: 106119.
- HYPE OI rows: 105619.

## Validation

Commands run:

```powershell
uv run python -m compileall src tests scripts
uv run pytest tests/ -v
uv run python scripts/collect_liquidations.py --report-only
```

Results:

- Compile: PASS
- Pytest: PASS, 173 passed
- Liquidation report-only: PASS

## Next Exact Implementation Step

Add observation-only liquidation collector status to paper snapshots by reading `Store.liquidation_collection_report()` and attaching a `liquidation_collector_status` object without feeding it into signals, risk, entries, or trading.
