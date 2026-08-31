# Foundation Data Completion Report

Date: 2026-06-01

## Scope Completed

- Real BTC/ETH regime verified through stored BTC/ETH 1h and 4h candles.
- BTC 1h, BTC 4h, ETH 1h, and ETH 4h trend state is passed into regime snapshots.
- No synthetic HYPE-as-BTC proxy remains; missing BTC/ETH data leaves macro trend as unavailable.
- HYPE open-interest storage now includes asset, timestamp, open interest, source, and raw snapshot JSON.
- HYPE funding storage now includes asset, timestamp, funding rate, optional premium/index price, source, and raw snapshot JSON.
- Funding analytics added for percentile, acceleration, and sign flip.
- Paper signal snapshots expose BTC/ETH state plus latest HYPE OI/funding context for observation only.
- No liquidation strategy, buyback strategy, new strategy, risk-setting change, live trading enablement, or order placement was added.

## Rolling Lookbacks

- Funding percentile uses the latest signed funding rate's inclusive rank over the last 168 stored funding samples.
- Funding acceleration uses the latest funding rate minus the prior stored funding sample.
- Funding sign flip is true only when the latest and prior non-zero funding samples have opposite signs.

## Backfill

Command:

```text
uv run python scripts/seed_backfill.py --days 180
```

Result: PASS

Final inserted/updated command output:

```json
{"HYPE_15m_candles": 0, "HYPE_1h_candles": 0, "HYPE_4h_candles": 0, "HYPE_5m_candles": 1, "HYPE_funding": 0, "btc_eth_candles": 0}
```

The HYPE candle backfill was updated to page REST candle requests. Stored HYPE 5m/15m history remains limited by available exchange response coverage, but the stored ranges have no internal gaps.

## Stored Candle Counts

| Asset | Interval | Count | Missing gaps | Missing bars |
| --- | --- | ---: | ---: | ---: |
| HYPE | 5m | 5027 | 0 | 0 |
| HYPE | 15m | 5009 | 0 | 0 |
| HYPE | 1h | 4321 | 0 | 0 |
| HYPE | 4h | 1081 | 0 | 0 |
| BTC | 1h | 4320 | 0 | 0 |
| BTC | 4h | 1080 | 0 | 0 |
| ETH | 1h | 4320 | 0 | 0 |
| ETH | 4h | 1080 | 0 | 0 |

## Storage Readiness

- HYPE OI rows present: 105619
- HYPE funding rows present: 106119
- OI storage: PASS
- Funding storage: PASS
- Funding analytics: PASS
- Paper snapshot OI/funding exposure: PASS

## Validation

- `uv run python -m compileall src tests scripts`: PASS
- `uv run pytest tests/ -v`: PASS, 173 passed
