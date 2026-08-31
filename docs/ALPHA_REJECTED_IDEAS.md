# Alpha Rejected Ideas

Scope: research tracking only. This document does not create signals, change strategy logic, tune risk, enable trading, or place orders.

Last updated: `2026-08-31 UTC`

The locked direction policy and the three research books are documented in
[`docs/POLICY.md`](POLICY.md) and [`docs/RESEARCH.md`](RESEARCH.md). The historical
HYPE 5m vol-breakout path is isolated as `REJECTED_GENERIC` and is not the research default.

## Rejected For Promotion

| Idea | Status | Evidence | Reason | Reopen condition |
| --- | --- | --- | --- | --- |
| Standalone OI divergence | REJECTED for standalone promotion | `docs/OI_DIVERGENCE_OUT_OF_SAMPLE.md` | OOS check had only 2 target samples. Raw target mean was positive, but top/bottom-5 outlier removal was unavailable and the funding percentile high + BTC bearish interaction had 0 OOS samples. | Revisit only with enough fresh OOS target rows for outlier removal and nonzero samples in the intended HYPE-specific interaction. |
| Standalone funding | REJECTED as standalone signal | `docs/FUNDING_RESEARCH.md` | No funding state cleared the evidence gate. Interesting pockets were tiny, regime-clustered, or near baseline. | Revisit only if funding reset is used as context with OI, liquidation clusters, or BTC regime rather than as a standalone entry signal. |
| Funding + OI interaction | WATCH / underpowered, not promotable | `docs/FUNDING_OI_INTERACTION_RESEARCH.md` | Best raw interaction had N=1. No requested slice reached N >= 20, and BTC context was stale versus later HYPE/OI/funding rows. | Revisit after more synchronized OI/funding/BTC data exists and interaction slices have real sample size. |
| Generic range sweep | REJECTED for promotion | `docs/HYPE_RANGE_SWEEP_STRATEGY.md`, `data/research/range_sweep_trades.csv`, `data/research/range_sweep_ranges.csv` | PF 0.31, long PF 0.00, short PF 0.36, max drawdown -4.64R, only 8 candidate trades, and 12.5% trade win rate. | Revisit only if combined with liquidation clusters, OI collapse, funding reset, or buyback-support context. |

## Current Read

| Item | Current answer |
| --- | --- |
| Best proven component | BTC regime |
| Highest-upside unproven component | Liquidation clusters |
| Most important action | Keep collecting liquidation, OI, and funding data |

## Practical Rule

Do not promote generic chart patterns or standalone derivatives-data features into the bot. HYPE needs context: liquidation clusters, OI collapse, funding reset, BTC regime, and buyback-support evidence.
