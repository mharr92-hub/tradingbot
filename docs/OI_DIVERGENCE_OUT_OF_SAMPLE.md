# OI Divergence Out Of Sample Shadow Validation

Scope: research-only shadow validation. No strategy changes, trade signals, risk changes, trading enablement, or orders were created.

## Inputs

- Database: `data/hype.db`
- Previous research window end: `2026-05-31T23:45:00+00:00`
- OOS CSV: `data/research/oi_divergence_oos.csv`
- OOS observation window: `2026-05-31T23:50:00+00:00` to `2026-06-01T02:45:00+00:00`
- Latest OI timestamp used: `2026-06-01T00:15:00.003000+00:00`
- OOS observations with 1h labels: `36`
- Target setup: `price down / OI down`
- Target horizon: `1h`
- Target samples: `2`
- Class counts: `{'price_down_oi_up': 2, 'price_up_oi_down': 1, 'price_down_oi_down': 2, 'price_up_oi_up': 2, 'flat_or_zero_delta': 29}`
- BTC regime counts: `{'MIXED': 14, 'BEAR': 22}`

## Method

- Observations are HYPE 5m candle closes strictly after the previous research window.
- Classification uses same-bar HYPE price delta and latest open-interest delta versus the prior 5m observation.
- Forward return is the close-to-close 1h return in basis points.
- Funding percentile uses the same inclusive 168-point lookback as the prior research tooling.
- BTC regime uses the latest completed BTC 1h/4h context; `BEAR` means both completed contexts are bearish.
- Random timestamp baseline uses `10000` seeded draws of `2` OOS timestamps from all available OOS rows, seed `20260601`.
- Top/bottom-5 outlier removal is only considered available when more than 10 target samples exist.

## Target Result

| Slice | N | Mean bps | Median bps | Win rate | Worst bps | Best bps | Std bps |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| target: price down / OI down | 2 | 140.23 | 140.23 | 100.00% | 74.65 | 205.82 | 92.75 |
| target + funding percentile high | 0 | n/a | n/a | n/a | n/a | n/a | n/a |
| target + funding percentile low | 1 | 74.65 | 74.65 | 100.00% | 74.65 | 74.65 | 0.00 |
| target + BTC bearish | 2 | 140.23 | 140.23 | 100.00% | 74.65 | 205.82 | 92.75 |
| target + BTC chop/risk-off | 0 | n/a | n/a | n/a | n/a | n/a | n/a |
| target + funding high + BTC bearish | 0 | n/a | n/a | n/a | n/a | n/a | n/a |

## Baselines

| Baseline | N | Mean bps | Median bps | Win rate | Worst bps | Best bps | Std bps |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| unconditional OOS 1h timestamps | 36 | 10.71 | 30.79 | 58.33% | -227.91 | 266.90 | 117.97 |
| random timestamp baseline means | 10000 | 9.82 | 11.21 | 55.53% | -211.71 | 236.36 | 82.18 |

## Comparisons

- Target mean minus unconditional mean: `129.52 bps`
- Target mean minus random timestamp baseline mean: `130.41 bps`
- Random baseline percentile of target mean: `94.41%`
- Outlier-removed mean: `n/a bps`
- Survives outlier removal: `NO`
- Beats unconditional baseline: `YES`

## Decision

Decision rules require positive mean, win rate above 55%, positive outlier-removed mean, and a mean above the unconditional baseline.

- Mean positive: `YES`
- Win rate > 55%: `YES`
- Survives outlier removal: `NO`
- Beats unconditional baseline: `YES`
- Classification: **WATCH_ONLY**

## Notes

- The target printed strong raw OOS returns, but only two target samples were available.
- The requested funding percentile high + BTC bearish stress test had zero target samples in this OOS slice.
- Open interest updates stopped shortly after the OOS window began, leaving most later OOS rows as flat/zero-delta observations.
- Because outlier removal is unavailable at N=2, this cannot be promoted under the requested decision rules.

## Next Exact Step

Collect more fresh OOS rows until the target setup has enough samples for top/bottom-5 outlier removal, then rerun this same shadow validation.
