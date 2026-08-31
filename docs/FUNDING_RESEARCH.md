# Funding Research

Scope: research only. No trade signals, strategy changes, risk changes, sizing changes, or trading behavior changes. This report measures whether funding state contains measurable forward-return edge in HYPE.

## Method

- Asset: `HYPE`.
- Funding state is computed on a fixed hourly clock, identical for every horizon:
  - `rate(h)`: latest funding snapshot at or before each hour boundary.
  - `percentile(h)`: inclusive percentile of `rate(h)` within the trailing 720h (30d); needs >= 336h filled.
  - `acceleration(h)`: one-hour funding velocity, `rate(h) - rate(h-1)`.
  - `sign_flip(h)`: `sign(rate(h)) != sign(rate(h-1))`, both non-zero.
- Forward returns: one bar ahead on each horizon's NATIVE candle grid (non-overlapping windows within a horizon).
- `episodes`: distinct contiguous entries into a state. Adjacent hourly bars in the same funding regime are NOT independent, so episodes is the honest effective-sample proxy.
- All returns in basis points (1 bp = 0.01%). `excess` = state mean minus the horizon baseline mean.
- `t` is an approximate Welch statistic of (state mean - baseline mean); it understates autocorrelation within episodes and should be read together with `episodes`, not alone.

## Sample

- Window: `2025-12-03T05:00:00+00:00` -> `2026-06-01T00:55:00+00:00`

| Horizon | Anchors | First anchor | Last anchor |
| --- | ---: | --- | --- |
| 5m | 4993 | 2026-05-14T16:55:00+00:00 | 2026-06-01T00:55:00+00:00 |
| 15m | 4997 | 2026-04-09T23:45:00+00:00 | 2026-06-01T00:45:00+00:00 |
| 1h | 4316 | 2025-12-03T05:00:00+00:00 | 2026-06-01T00:00:00+00:00 |
| 4h | 1079 | 2025-12-03T08:00:00+00:00 | 2026-06-01T00:00:00+00:00 |

- Observation CSV: `data/research/funding_observations.csv`

## Conditional forward returns — 5m

| State | Count | Episodes | Mean | Median | Win rate | Excess vs base | t |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| baseline (all anchors) | 4993 | 1 | +1.13 bps | +1.44 bps | 51.3% | — | — |
| funding positive (rate > 0) | 4873 | 4 | +1.20 bps | +1.43 bps | 51.3% | +0.07 bps | +0.09 |
| funding negative (rate < 0) | 120 | 3 | -1.64 bps | +2.43 bps | 51.7% | -2.77 bps | -0.91 |
| percentile high (>= 80) | 4261 | 5 | +1.17 bps | +0.98 bps | 51.0% | +0.04 bps | +0.05 |
| percentile low (<= 20) | 732 | 4 | +0.90 bps | +2.92 bps | 53.3% | -0.23 bps | -0.19 |
| percentile mid (20-80) | 0 | 0 | n/a | n/a | n/a | n/a | n/a |
| acceleration rising (top quintile) | 4849 | 7 | +1.07 bps | +1.43 bps | 51.3% | -0.06 bps | -0.08 |
| acceleration falling (bottom quintile) | 4861 | 8 | +1.08 bps | +1.35 bps | 51.3% | -0.05 bps | -0.07 |
| funding sign flip (any) | 72 | 5 | -0.16 bps | -0.65 bps | 50.0% | -1.29 bps | -0.38 |
| flip to positive | 36 | 3 | +0.63 bps | -5.01 bps | 44.4% | -0.50 bps | -0.11 |
| flip to negative | 36 | 3 | -0.95 bps | +4.22 bps | 55.6% | -2.08 bps | -0.43 |

## Conditional forward returns — 15m

| State | Count | Episodes | Mean | Median | Win rate | Excess vs base | t |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| baseline (all anchors) | 4997 | 1 | +1.34 bps | +1.24 bps | 51.8% | — | — |
| funding positive (rate > 0) | 4957 | 4 | +1.39 bps | +1.22 bps | 51.8% | +0.05 bps | +0.06 |
| funding negative (rate < 0) | 40 | 3 | -4.94 bps | +11.60 bps | 57.5% | -6.28 bps | -0.72 |
| percentile high (>= 80) | 4753 | 5 | +1.27 bps | +1.20 bps | 51.6% | -0.07 bps | -0.08 |
| percentile low (<= 20) | 244 | 4 | +2.71 bps | +5.83 bps | 56.1% | +1.37 bps | +0.43 |
| percentile mid (20-80) | 0 | 0 | n/a | n/a | n/a | n/a | n/a |
| acceleration rising (top quintile) | 4949 | 7 | +1.26 bps | +1.22 bps | 51.7% | -0.08 bps | -0.09 |
| acceleration falling (bottom quintile) | 4953 | 8 | +1.28 bps | +1.22 bps | 51.8% | -0.07 bps | -0.07 |
| funding sign flip (any) | 24 | 5 | -0.29 bps | +10.63 bps | 66.7% | -1.63 bps | -0.18 |
| flip to positive | 12 | 3 | +2.31 bps | +6.11 bps | 66.7% | +0.96 bps | +0.08 |
| flip to negative | 12 | 3 | -2.89 bps | +18.59 bps | 66.7% | -4.23 bps | -0.32 |

## Conditional forward returns — 1h

| State | Count | Episodes | Mean | Median | Win rate | Excess vs base | t |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| baseline (all anchors) | 4316 | 1 | +2.25 bps | +1.65 bps | 50.6% | — | — |
| funding positive (rate > 0) | 4305 | 5 | +2.26 bps | +1.63 bps | 50.6% | +0.00 bps | +0.00 |
| funding negative (rate < 0) | 11 | 4 | +0.85 bps | +12.27 bps | 54.5% | -1.40 bps | -0.04 |
| percentile high (>= 80) | 3917 | 8 | +2.91 bps | +1.81 bps | 50.8% | +0.66 bps | +0.29 |
| percentile low (<= 20) | 64 | 7 | +9.91 bps | +11.03 bps | 56.2% | +7.65 bps | +0.65 |
| percentile mid (20-80) | 0 | 0 | n/a | n/a | n/a | n/a | n/a |
| acceleration rising (top quintile) | 4255 | 40 | +2.47 bps | +1.67 bps | 50.6% | +0.21 bps | +0.10 |
| acceleration falling (bottom quintile) | 4264 | 41 | +2.29 bps | +1.58 bps | 50.6% | +0.04 bps | +0.02 |
| funding sign flip (any) | 8 | 6 | +31.90 bps | +33.19 bps | 62.5% | +29.64 bps | +0.87 |
| flip to positive | 4 | 4 | +21.25 bps | +39.89 bps | 75.0% | +18.99 bps | +0.43 |
| flip to negative | 4 | 4 | +42.55 bps | +20.43 bps | 50.0% | +40.29 bps | +0.78 |

## Conditional forward returns — 4h

| State | Count | Episodes | Mean | Median | Win rate | Excess vs base | t |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| baseline (all anchors) | 1079 | 1 | +9.01 bps | +2.43 bps | 50.9% | — | — |
| funding positive (rate > 0) | 1076 | 3 | +8.83 bps | +2.21 bps | 50.8% | -0.18 bps | -0.02 |
| funding negative (rate < 0) | 3 | 2 | +73.13 bps | +143.43 bps | 66.7% | +64.12 bps | +0.91 |
| percentile high (>= 80) | 982 | 3 | +11.60 bps | +4.01 bps | 51.0% | +2.59 bps | +0.29 |
| percentile low (<= 20) | 14 | 2 | +39.42 bps | +87.53 bps | 71.4% | +30.41 bps | +0.77 |
| percentile mid (20-80) | 0 | 0 | n/a | n/a | n/a | n/a | n/a |
| acceleration rising (top quintile) | 1065 | 13 | +8.71 bps | +1.36 bps | 50.6% | -0.31 bps | -0.03 |
| acceleration falling (bottom quintile) | 1063 | 14 | +10.00 bps | +4.01 bps | 51.1% | +0.99 bps | +0.11 |
| funding sign flip (any) | 3 | 3 | -74.73 bps | -97.37 bps | 33.3% | -83.74 bps | -0.85 |
| flip to positive | 1 | 1 | -270.25 bps | -270.25 bps | 0.0% | -279.27 bps | +0.00 |
| flip to negative | 2 | 2 | +23.03 bps | +23.03 bps | 50.0% | +14.02 bps | +0.16 |

## Coverage and regime caveat

- Over the 1h sample, funding was POSITIVE in 4305/4316 hours (99.7%); negative in only 11.
- Sign flips: 8 hourly anchors. Low-percentile (<= 20): 64. Mid-percentile (20-80): 0.
- The percentile bucket is effectively bimodal: funding snapshots carry heavy ties (repeated plateau values), so inclusive percentile saturates to the extremes and the mid bucket is near-empty. Percentile, as computed, behaves closer to a level/sign proxy than a smooth continuous rank in this window.
- The window is a near-monotonic HYPE uptrend. The funding states that would carry long-side edge (negative funding, low percentile, sign flips) are precisely the ones that barely occur, so this sample can neither confirm nor refute funding edge.

## Headline

- Strongest adequately-sampled funding state: **acceleration falling (bottom quintile) @ 4h** — mean +10.00 bps, excess +0.99 bps, win 51.1%, n=1063, episodes=14, t=+0.11.
- Weakest adequately-sampled funding state: **acceleration rising (top quintile) @ 4h** — mean +8.71 bps, excess -0.31 bps, win 50.6%, n=1065, episodes=13, t=-0.03.
- Largest RAW separation (underpowered, likely noise): **flip to positive @ 4h** — excess -279.27 bps on n=1, episodes=1, t=+0.00. Reported for transparency; not interpretable.

- Evidence of edge: **NO**
- Basis: No funding state cleared the evidence gate (|excess| >= 5 bps, |t| >= 2, n >= 100, episodes >= 10). Every state that separates from baseline does so only on tiny, regime-clustered samples (negative funding, low percentile, and sign flips are rare in this window).
