# Funding + OI Interaction Research

Scope: research only. No trade signals, strategy changes, risk changes, trading enablement, threshold tuning, or orders were created.

## Headline

- Best raw interaction (no requested slice reached N >= 20): `price down / OI down + funding falling / funding percentile low <= 20 / ALL / 1h`.
- Sample count: `1`.
- Mean return: `+262.65 bps`.
- Win rate: `100.00%`.
- Beats baseline: `YES`.
- Classification: **WATCH**.

## Method

- Observation time: HYPE 5m candle close.
- OI class: current HYPE 5m close delta crossed with latest OI delta versus the previous 5m observation.
- Funding rising/falling: latest stored funding acceleration sign at the observation time.
- Funding percentile high/low uses existing research thresholds: high >= `80`, low <= `20`.
- Funding acceleration intensity uses the existing funding-research convention: top/bottom quintile of observed acceleration values.
- Funding sign flip compares the latest funding sample with the immediately prior nonzero-signed sample.
- Forward labels: exact close-to-close HYPE 5m candle matches at 5m, 15m, 1h, and 4h.
- BTC buckets: BULL -> BTC_BULLISH, BEAR -> BTC_BEARISH, MIXED/UNKNOWN -> BTC_CHOP.
- Controls: every row compares against unconditional horizon drift and a 10,000-draw random timestamp baseline with the same sample size.

## Data Window

- Observations: `1368`.
- Observation window: `2026-05-27T15:55:00+00:00` -> `2026-06-02T10:25:00+00:00`.
- Latest HYPE 5m candle: `2026-06-02T10:20:00+00:00`.
- Latest OI: `2026-06-02T10:29:17.272000+00:00`.
- Latest funding: `2026-06-02T10:29:17.272000+00:00`.
- Latest local BTC regime candle: `2026-06-01T03:00:00+00:00`.
- Skipped rows without previous candle: `3`.
- Skipped rows without OI: `3730`.
- Skipped rows without previous OI: `1`.
- Acceleration top quintile threshold: `0.0`.
- Acceleration bottom quintile threshold: `0.0`.

BTC caveat: the local BTC regime context is older than the latest HYPE/OI/funding rows, so BTC interaction rows are useful for shadow research but not promotion.

## Unconditional Baselines

| Horizon | N | Mean | Median | Win rate |
| --- | ---: | ---: | ---: | ---: |
| 5m | 1365 | +1.13 bps | +1.67 bps | 51.50% |
| 15m | 1360 | +3.49 bps | +2.32 bps | 51.91% |
| 1h | 1344 | +14.28 bps | +8.29 bps | 53.94% |
| 4h | 1272 | +70.98 bps | +61.16 bps | 60.69% |

## Base Requested Interactions

| Interaction | Horizon | N | Mean | Median | Win | Excess | Random excess | Beats |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| price down / OI down + funding falling | 15m | 1 | +151.90 bps | +151.90 bps | 100.00% | +148.41 bps | +148.62 bps | YES |
| price down / OI down + funding falling | 1h | 1 | +262.65 bps | +262.65 bps | 100.00% | +248.37 bps | +245.85 bps | YES |
| price down / OI down + funding falling | 4h | 1 | +79.09 bps | +79.09 bps | 100.00% | +8.11 bps | +6.91 bps | YES |
| price down / OI down + funding falling | 5m | 1 | +41.91 bps | +41.91 bps | 100.00% | +40.79 bps | +41.11 bps | YES |
| price down / OI down + funding rising | 15m | 1 | -57.11 bps | -57.11 bps | 0.00% | -60.60 bps | -60.83 bps | NO |
| price down / OI down + funding rising | 1h | 1 | +148.44 bps | +148.44 bps | 100.00% | +134.16 bps | +133.73 bps | YES |
| price down / OI down + funding rising | 4h | 1 | -59.98 bps | -59.98 bps | 0.00% | -130.96 bps | -128.48 bps | NO |
| price down / OI down + funding rising | 5m | 1 | -98.00 bps | -98.00 bps | 0.00% | -99.13 bps | -99.56 bps | NO |
| price up / OI up + funding falling | 15m | 1 | +109.53 bps | +109.53 bps | 100.00% | +106.04 bps | +105.52 bps | YES |
| price up / OI up + funding falling | 1h | 1 | +211.74 bps | +211.74 bps | 100.00% | +197.46 bps | +198.03 bps | YES |
| price up / OI up + funding falling | 4h | 1 | +52.40 bps | +52.40 bps | 100.00% | -18.57 bps | -18.12 bps | NO |
| price up / OI up + funding falling | 5m | 1 | -0.61 bps | -0.61 bps | 0.00% | -1.74 bps | -1.66 bps | NO |
| price up / OI up + funding rising | 15m | 2 | -55.27 bps | -55.27 bps | 0.00% | -58.77 bps | -58.86 bps | NO |
| price up / OI up + funding rising | 1h | 2 | +1.90 bps | +1.90 bps | 50.00% | -12.38 bps | -11.16 bps | NO |
| price up / OI up + funding rising | 4h | 2 | -138.03 bps | -138.03 bps | 0.00% | -209.00 bps | -207.52 bps | NO |
| price up / OI up + funding rising | 5m | 2 | -18.33 bps | -18.33 bps | 50.00% | -19.46 bps | -19.71 bps | NO |

## Strongest Funding State Overlays

| Interaction | Funding state | BTC | Horizon | N | Mean | Win | Excess | Random excess | Pctl |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |

## BTC Regime Interactions

| Interaction | Funding state | BTC | Horizon | N | Mean | Win | Excess | Random excess | Pctl |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |

## Classification Rules

- REJECTED: no eligible interaction has positive mean and beats both unconditional and random baselines.
- WATCH: interaction is positive or interesting but underpowered, regime-stale, or fails promotion gates.
- PAPER_SIGNAL_CANDIDATE: N >= 30, positive mean, win rate > 55%, beats both baselines, and random percentile >= 90.
- PAPER_SIGNAL_READY: N >= 100 with the same gates and random percentile >= 95. BTC context must be fresh before promotion.

Current classification: **WATCH**

## Artifacts

- Aggregate CSV: `data/research/funding_oi_interaction.csv`.
- Validation log: `logs/funding_oi_interaction_validation.txt`.
