# Confidence Telemetry Analysis

Sources:
- `logs/paper_confidence_observation.log`
- `logs/paper_confidence_summary.md`
- SQLite `journal` rows for the clean confidence run
- signal telemetry records with `paper_signal_confidence_v1`

Run window: 2026-05-28 09:44:35 -0500 to 2026-05-28 15:44:35 -0500.

## 1. Runtime Summary

- Duration: 6h 00m 00s
- Signal evaluations: 72
- Valid signals: 0
- Planned trades: 0
- Orders placed: 0
- Reconnect warnings: 0
- Errors: 0
- Market events: 150,836
- Candle collection: 72 5m, 24 15m, 6 1h, 2 4h
- Runtime status: stable paper mode, no live order path used

## 2. Confidence Distribution

Current signal telemetry persists confidence correctly, but rejected `SignalDecision` objects currently emit final `confidence_score = 0.0`. Because every evaluated long and short was rejected, all final confidence scores are 0.0.

| Scope | Count | Average | Median | Min | Max |
|---|---:|---:|---:|---:|---:|
| All side evaluations | 144 | 0.00 | 0.00 | 0.00 | 0.00 |
| Longs | 72 | 0.00 | 0.00 | 0.00 | 0.00 |
| Shorts | 72 | 0.00 | 0.00 | 0.00 | 0.00 |
| Planned trades | 0 | N/A | N/A | N/A | N/A |

Interpretation: confidence persistence is working, but near-miss quality cannot yet be measured from final confidence because blocked candidates are all scored as zero.

## 3. Near-Miss Analysis

| Band | Count |
|---|---:|
| Confidence 40-49 | 0 |
| Confidence 45-49 | 0 |
| Confidence 48-49 | 0 |

Were many signals barely rejected? No, not by recorded confidence. Every rejected side evaluation had final confidence 0.0, so there were no 40-49 near misses. Component telemetry suggests the run was dominated by hard gates, not barely missed confidence thresholds.

## 4. Rejection Analysis

Percentages use 144 side-level rejected evaluations as the denominator.

| Category | Count | Percentage |
|---|---:|---:|
| Regime restrictions | 99 | 68.8% |
| Trend alignment | 11 | 7.6% |
| 15m confirmation | 0 | 0.0% |
| Volume confirmation | 0 | 0.0% |
| Structure | 0 | 0.0% |
| OI | 0 | 0.0% |
| Funding | 0 | 0.0% |
| Anti-parabolic | 0 | 0.0% |

Additional high-impact rejection outside the requested category list:
- Short downside breakdown missing: 26, or 18.1% of side-level rejected evaluations.

Raw top rejection reasons:
- `short:regime_not_short_allowed`: 46
- `long:strict_chop_required`: 27
- `long:regime_not_long_allowed`: 26
- `short:downside_breakdown_required`: 26
- `long:trend_filter_failed`: 11
- `long:squeeze_release_up_required`: 8

## 5. Long Engine Assessment

Classification: too strict.

Longs were correctly blocked during BEAR, but the long engine produced zero valid signals across 9 BULL evaluations and 37 CHOP evaluations. The pressure points were:
- CHOP strictness: 27 blocks
- Trend alignment: 11 blocks
- Squeeze release requirement: 8 blocks

15m confirmation and volume confirmation did not directly block longs in this sample.

## 6. Short Engine Assessment

Classification: reasonable for safety, too strict for trade frequency.

Shorts were correctly blocked outside BEAR. In BEAR, however, all 26 short attempts failed the downside-breakdown requirement, resulting in zero valid shorts and zero planned trades.

This is safe behavior, but the 6-hour sample is below the target trading cadence.

## 7. Bullish Bias Assessment

Yes, regime logic correctly overrode bullish bias when the market was bearish. Longs were blocked 26 times by bearish regime restrictions. That behavior is correct for safety.

The concern is not bearish override. The concern is that BULL and CHOP windows still produced no long entries.

## 8. Tuning Readiness

Choice: B. Minor tuning.

Reason:
- Runtime and safety were stable.
- Orders placed remained zero.
- 15m confirmation, volume confirmation, funding, OI, anti-parabolic, spread, slippage, and risk limits were not the problem in this run.
- The strategy produced zero valid signals from 72 evaluations, which is below the target cadence.
- Rejections concentrate around CHOP long strictness, long trend/squeeze gating, and short downside-breakdown gating.

This does not justify major tuning. It does justify one small controlled paper/backtest experiment.

## 9. Recommended First Adjustment

First parameter/gate to test: CHOP long strictness gate (`strict_chop_ok`).

Do not change it yet. Test only one adjustment first: make CHOP long eligibility slightly less binary while preserving the 15m confirmation, volume confirmation, ATR stops, anti-parabolic filter, and risk gates.

Reason: `long:strict_chop_required` was the largest actionable long-side rejection with 27 blocks, while 15m and volume had zero direct failures.

## 10. Launch Assessment

Recommendation: run 7-day paper.

I would not start $100 live yet. The paper runtime is stable, but the confidence run produced zero valid signals and zero planned trades. Before live trading, the bot needs a longer paper sample that includes multiple BULL, CHOP, and BEAR cycles and demonstrates planned trades without loosening safety gates.

Launch readiness:
- Keep observing: yes
- Run overnight: useful, but not sufficient alone
- Run 7-day paper: recommended
- Start $100 live: blocked

Next exact step: run a 7-day paper observation with confidence telemetry enabled, then test exactly one CHOP long strictness adjustment in offline backtest/paper comparison.
