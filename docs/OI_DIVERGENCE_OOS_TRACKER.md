# OI Divergence OOS Tracker

Scope: shadow validation only. No trade signals, strategy changes, risk changes, trading enablement, threshold tuning, or orders were created.

## Target Setup

- Class: `price down / OI down`
- Horizon: `1h` forward return
- Key interaction to watch: `funding percentile high + BTC bearish`
- In-sample data remains separate in `data/research/oi_divergence_observations.csv`.
- OOS tracker data lives in `data/research/oi_divergence_oos.csv`.

## Append Status

- New rows added this update: `61`
- Rows are added only when the prior 5m candle and exact 1h future candle are both present.
- Skipped rows at collection gaps: `2`
- Skipped rows without exact 1h future candle: `24`
- Latest OI timestamp available in OOS rows: `2026-06-02T09:24:59.206000+00:00`
- Latest funding timestamp available in OOS rows: `2026-06-02T09:24:59.206000+00:00`
- Current OOS window: `2026-05-31T23:50:00+00:00` to `2026-06-02T09:25:00+00:00`
- Latest local BTC/ETH regime context candle: `2026-06-01T03:00:00+00:00`

## OOS Sample

- Total OOS rows: `97`
- Target setup rows: `21`
- Target + BTC bearish rows: `2`
- Target + funding percentile high rows: `19`
- Target + funding percentile high + BTC bearish rows: `0`
- Class counts: `{'price_down_oi_up': 18, 'price_up_oi_down': 19, 'price_down_oi_down': 21, 'price_up_oi_up': 10, 'flat_or_zero_delta': 29}`
- BTC regime counts: `{'MIXED': 14, 'BEAR': 22, 'BULL': 61}`

## Performance

| Slice | N | Mean bps | Median bps | Win rate | Worst bps | Best bps | Std bps |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| all OOS timestamps | 97 | -40.53 | -44.04 | 32.99% | -244.42 | 266.90 | 97.79 |
| target: price down / OI down | 21 | -60.52 | -72.55 | 19.05% | -239.87 | 205.82 | 91.83 |
| target + BTC bearish | 2 | 140.23 | 140.23 | 100.00% | 74.65 | 205.82 | 92.75 |
| target + funding percentile high | 19 | -81.65 | -95.49 | 10.53% | -239.87 | 41.20 | 62.79 |
| target + funding high + BTC bearish | 0 | n/a | n/a | n/a | n/a | n/a | n/a |
| random timestamp baseline means | 10000 | -40.74 | -41.10 | 1.79% | -105.63 | 30.88 | 18.78 |

## Baseline Comparisons

- Target mean: `-60.52 bps`
- Unconditional OOS mean: `-40.53 bps`
- Target minus unconditional: `-19.99 bps`
- Random timestamp baseline mean: `-40.74 bps`
- Target minus random timestamp baseline: `-19.78 bps`
- Random baseline percentile of target mean: `14.56%`
- Outlier-removed mean: `-76.42 bps`
- Edge survives outliers: `NO`
- Beats unconditional baseline: `NO`
- Beats random baseline: `NO`

## Classification

- `N < 30`: `WATCH_ONLY`
- `N >= 30` and edge survives outliers: `PAPER_SIGNAL_CANDIDATE`
- `N >= 100` and beats baseline/OOS: `PAPER_SIGNAL_READY`

Current classification: **WATCH_ONLY**

## Next Exact Step

Continue read-only collection until the target setup reaches at least 30 OOS samples, then rerun this validation with outlier removal.
