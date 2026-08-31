# Alpha Lab Health Report

Scope: data-health reporting only. This document does not create signals, create strategies, tune risk, enable trading, or place orders.

Generated: `2026-06-15 UTC`

## Headline

| Item | Status |
| --- | --- |
| Data quality status | **NOT READY** |
| Reason | Liquidation collection has `0` events, all live research feeds are stale as of this snapshot, and HYPE 5m candles have missing intervals in the local DB span. |
| Next milestone | `100` liquidation events |
| Current strongest proven component | BTC regime |
| Current highest-upside unproven component | Liquidation clusters |
| Next exact step | Keep collectors running until liquidation/OI/funding data is fresh and liquidation events reach the first milestone. |

## Current Counts

| Dataset | Rows | First UTC | Latest UTC | Days spanned | Freshness as of 2026-06-15 UTC |
| --- | ---: | --- | --- | ---: | --- |
| Liquidation events | 0 | n/a | n/a | 0.00 | No events collected |
| HYPE open interest | 128,209 | 2026-05-27T15:45:33.048000+00:00 | 2026-06-02T10:29:17.272000+00:00 | 5.78 | stale by 301.5 hours |
| HYPE funding | 128,709 | 2025-12-03T04:00:00.010000+00:00 | 2026-06-02T10:29:17.272000+00:00 | 181.27 | stale by 301.5 hours |
| HYPE 5m candles | 5,102 | 2026-05-14T16:50:00+00:00 | 2026-06-02T10:20:00+00:00 | 18.73 | stale by 301.7 hours |
| BTC 1h candles | 4,320 | 2025-12-03T04:00:00+00:00 | 2026-06-01T03:00:00+00:00 | 179.96 | stale by 333.0 hours |
| BTC 4h candles | 1,080 | 2025-12-03T04:00:00+00:00 | 2026-06-01T00:00:00+00:00 | 179.83 | stale by 336.0 hours |

## Research-Usable Overlap

| Requirement | Current read |
| --- | --- |
| Required overlap | HYPE 5m candles + HYPE OI + HYPE funding + BTC 1h + BTC 4h |
| Overlap start | 2026-05-27T15:45:33.048000+00:00 |
| Overlap end | 2026-06-01T00:00:00+00:00 |
| Days usable | 4.34 |
| Limiting dataset | BTC 4h latest candle in the overlap calculation |

This overlap is enough for small research checks, not enough for liquidation-cluster alpha validation.

## Liquidation Milestones

| Milestone | Current progress | Status |
| ---: | ---: | --- |
| 100 events | 0 / 100 | not started |
| 300 events | 0 / 300 | not started |
| 500 events | 0 / 500 | not started |

Liquidation storage is present and required-field integrity is clean (`0` malformed stored rows), but no liquidation events have been collected yet.

## Missing Intervals

| Series | Rows | Expected rows in stored span | Missing intervals |
| --- | ---: | ---: | ---: |
| HYPE 5m | 5,102 | 5,395 | 293 |
| HYPE 1h | 4,321 | 4,321 | 0 |
| HYPE 4h | 1,081 | 1,081 | 0 |
| BTC 1h | 4,320 | 4,320 | 0 |
| BTC 4h | 1,080 | 1,080 | 0 |
| ETH 1h | 4,320 | 4,320 | 0 |
| ETH 4h | 1,080 | 1,080 | 0 |

BTC/ETH 5m rows are absent by design for the current regime workflow; BTC/ETH regime uses 1h and 4h candles.

## Collector Uptime

| Collector / feed | Evidence | Status |
| --- | --- | --- |
| OI/funding/HYPE candle feed | `logs/oi_funding_collection_session.log` recorded a bounded 6h session ending with `new_oi_rows=20996`, `new_funding_rows=20996`, `new_5m_candle_rows=72`, `reconnects=0`, `errors=0`. | Last bounded session healthy |
| Liquidation collector | No stored liquidation events and no durable uptime ledger found in the local DB/report artifacts. | Not measurable from current artifacts |
| Paper/feed health probes | Existing paper health summaries show bounded historical runs, but they are not a persistent alpha-lab collector uptime source. | Informational only |

## Stale Data Warnings

- HYPE OI is stale: latest row is 2026-06-02T10:29:17.272000+00:00.
- HYPE funding is stale: latest row is 2026-06-02T10:29:17.272000+00:00.
- HYPE 5m candles are stale: latest row is 2026-06-02T10:20:00+00:00.
- BTC regime data is stale: latest BTC 1h row is 2026-06-01T03:00:00+00:00 and latest BTC 4h row is 2026-06-01T00:00:00+00:00.
- Liquidation cluster research is blocked until liquidation events are collected.

## Daily Tracking Targets

Track these once per day:

| Metric | Target direction |
| --- | --- |
| Liquidation events collected | increase toward 100, then 300, then 500 |
| HYPE OI rows collected | increase daily with fresh latest timestamp |
| HYPE funding rows collected | increase daily with fresh latest timestamp |
| BTC 1h/4h regime coverage | no missing intervals, latest timestamp current |
| HYPE 5m missing intervals | decrease or explain gaps |
| Collector uptime | record session duration, reconnects, and errors for each collector |

## Next Exact Step

Run and monitor collectors, then refresh this report after the next collection window. Do not add strategy logic until the liquidation/OI/funding dataset is fresh and liquidation events clear the first `100` event milestone.
