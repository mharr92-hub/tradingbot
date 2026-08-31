# OI Divergence Research

Scope: research only. No trade signals, strategy changes, risk changes, or trading behavior changes.

## Method

- Observation time: HYPE 5m candle close.
- Price: current HYPE 5m close.
- OI: latest stored HYPE open interest at or before the observation time.
- OI delta: current observation OI minus the prior observation OI.
- Funding: latest stored HYPE funding at or before the observation time.
- BTC/ETH regime: latest completed 1h and 4h trend context classified as BULL, BEAR, MIXED, or UNKNOWN.
- Labels: close-to-close forward returns at 5m, 15m, 1h, and 4h.
- Classification: price/OI movement over the current 5m observation interval.

## Sample

- Asset: `HYPE`
- Window start: `2026-05-27T15:55:00+00:00`
- Window end: `2026-05-31T23:45:00+00:00`
- Sample count: `1247`
- Classified observations: `366`
- Flat/zero-delta observations: `881`
- Observation CSV: `data/research/oi_divergence_observations.csv`

## Conditional Returns

| Class | Count | Avg 5m | Avg 15m | Avg 1h | Avg 4h | Win 1h |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| price up / OI up | 110 | 5.78 bps | 7.49 bps | 30.75 bps | 84.15 bps | 62.73% |
| price up / OI down | 85 | -9.51 bps | -15.04 bps | -7.99 bps | 7.04 bps | 48.24% |
| price down / OI up | 75 | 4.48 bps | 4.03 bps | 24.33 bps | 54.76 bps | 61.33% |
| price down / OI down | 96 | 1.96 bps | 14.48 bps | 37.57 bps | 46.16 bps | 61.46% |

## Strongest Combinations

| Combination | Count | Avg 5m | Avg 15m | Avg 1h | Avg 4h | Win 1h |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| price down / OI down / BTC BEAR / ETH MIXED | 21 | -5.74 bps | 10.17 bps | 51.93 bps | 149.68 bps | 71.43% |
| price up / OI up / BTC BEAR / ETH MIXED | 20 | 12.71 bps | 4.28 bps | 50.82 bps | 200.45 bps | 80.00% |
| price up / OI up / BTC MIXED / ETH MIXED | 25 | 1.24 bps | 5.53 bps | 41.75 bps | -34.11 bps | 68.00% |
| price down / OI down / BTC BEAR / ETH BEAR | 59 | 5.16 bps | 14.15 bps | 29.35 bps | 41.15 bps | 59.32% |
| price up / OI up / BTC BEAR / ETH BEAR | 65 | 5.39 bps | 9.23 bps | 20.34 bps | 93.86 bps | 55.38% |

## Weakest Combinations

| Combination | Count | Avg 5m | Avg 15m | Avg 1h | Avg 4h | Win 1h |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| price up / OI down / BTC BEAR / ETH BEAR | 57 | -7.22 bps | -9.95 bps | -1.35 bps | -7.13 bps | 49.12% |
| price down / OI up / BTC BEAR / ETH BEAR | 45 | -0.03 bps | -7.08 bps | 15.56 bps | 59.28 bps | 55.56% |
| price up / OI up / BTC BEAR / ETH BEAR | 65 | 5.39 bps | 9.23 bps | 20.34 bps | 93.86 bps | 55.38% |
| price down / OI down / BTC BEAR / ETH BEAR | 59 | 5.16 bps | 14.15 bps | 29.35 bps | 41.15 bps | 59.32% |
| price up / OI up / BTC MIXED / ETH MIXED | 25 | 1.24 bps | 5.53 bps | 41.75 bps | -34.11 bps | 68.00% |

## Evidence Of Edge

Evidence of edge: YES

YES: largest qualifying mean-return spread is 45.55 bps at 1h; strongest class is price down / OI down (37.57 bps), weakest class is price up / OI down (-7.99 bps). Evidence requires at least a 10 bps spread with positive strongest mean and negative weakest mean.
