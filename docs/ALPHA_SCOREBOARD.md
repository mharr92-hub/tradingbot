# Alpha Scoreboard

Scope: research tracking only. This document does not create signals, change strategy logic, change risk, enable trading, or place orders.

Last updated: `2026-06-15 UTC`

## Classification Ladder

| Level | Meaning |
| --- | --- |
| REJECTED | Tested and currently does not show usable edge. Can be reopened only with new data, a materially different feature definition, or a strong interaction. |
| WATCH | Plausible or partially supported, but not enough robust out-of-sample evidence to use as a paper signal. |
| PAPER_SIGNAL_CANDIDATE | Research edge is strong enough to design a paper-only shadow signal, with no live trading implication. |
| PAPER_SIGNAL_READY | Paper-only shadow validation has enough sample, survives robustness checks, and beats baseline. |
| LIVE_CANDIDATE | Paper signal has stable multi-regime evidence and is ready for a separate live-readiness review. |

## Current Scoreboard

| Alpha hypothesis | Classification | Sample count | OOS sample count | Mean return | Win rate | Strongest horizon | Strongest regime / context | Confidence level | Evidence source |
| --- | --- | ---: | ---: | ---: | ---: | --- | --- | --- | --- |
| OI divergence | WATCH | 96 target rows | 2 target rows | +37.57 bps IS / +140.23 bps OOS | 61.46% IS / 100.00% OOS | 1h | price down / OI down; BTC bearish; funding percentile high interaction was strongest IS but had 0 OOS samples | Low-Medium | `docs/OI_DIVERGENCE_DEEP_DIVE.md`, `docs/OI_DIVERGENCE_OUT_OF_SAMPLE.md` |
| Funding percentile | WATCH | 14 strongest percentile rows | 0 | +39.42 bps | 71.4% | 4h | funding percentile low; no regime interaction validated | Very Low | `docs/FUNDING_RESEARCH.md` |
| Funding acceleration | REJECTED | 1063 strongest acceleration rows | 0 | +10.00 bps | 51.1% | 4h | acceleration falling; no regime interaction validated | Low | `docs/FUNDING_RESEARCH.md` |
| Generic range sweep | REJECTED | 8 candidate trades across 29 detected ranges | 0 | -0.58 R average | 12.5% trade win rate | HYPE 5m range-sweep simulation | PF 0.31 total; long PF 0.00; short PF 0.36; max drawdown -4.64R | Low | `docs/HYPE_RANGE_SWEEP_STRATEGY.md`, `data/research/range_sweep_trades.csv`, `data/research/range_sweep_ranges.csv` |
| BTC regime | WATCH | 161 real-regime backtest trades | 0 | n/a as standalone forward return; expectancy -15.0216 in backtest | 57.76% trade win rate | HYPE 5m strategy backtest | Real BTC/ETH regime improved PF, drawdown, expectancy, and net return vs synthetic, but strategy remained unprofitable | Medium | `docs/BTC_ETH_REGIME_BACKTEST_REPORT.md` |
| Liquidation clusters | WATCH | 0 | 0 | n/a | n/a | n/a | No cluster model yet; `liquidation_events` currently has 0 stored rows | None | `docs/LIQUIDATION_DATA_COLLECTION.md` |
| Buyback intensity | WATCH | 0 | 0 | n/a | n/a | n/a | No fee / Assistance Fund / buyback intensity series collected yet | None | `docs/HYPE_ALPHA_RESEARCH_PLAN.md`; local `regime_history` has 0 rows |

Notes:

- IS means in-sample research window.
- OOS means fresh rows strictly after the previous OI research window.
- For OI divergence, current classification is held at `WATCH` because the OOS target sample is only `n=2`, top/bottom-5 outlier removal is unavailable, and the requested funding percentile high + BTC bearish interaction has `n=0` OOS samples.
- For funding percentile and funding acceleration, the funding report concluded no funding state cleared its evidence gate. Funding percentile remains `WATCH` because low-percentile pockets were directionally interesting but too small. Funding acceleration is `REJECTED` because larger acceleration slices showed minimal lift and near-baseline win rates.
- Generic range sweep is `REJECTED` for promotion. It generated only 8 candidate trades with PF 0.31, long PF 0.00, short PF 0.36, max drawdown -4.64R, and 12.5% trade win rate. Revisit only if combined with HYPE-specific context such as liquidation clusters, OI collapse, funding reset, or buyback-support context.
- BTC regime is tracked separately from the live strategy. It improved backtest quality versus a synthetic baseline, but it is not yet a standalone alpha edge and the strategy remained unprofitable in that report.
- Liquidation clusters and buyback intensity are unvalidated, not failed. They stay `WATCH` because the required data series are not available yet.

## Promotion Requirements

| Alpha hypothesis | Required evidence to move up one level |
| --- | --- |
| OI divergence | Move `WATCH -> PAPER_SIGNAL_CANDIDATE` only after a fresh OOS rerun has enough target rows for top/bottom-5 outlier removal, keeps mean return positive, keeps win rate above 55%, beats unconditional and random timestamp baselines, and produces nonzero samples for the funding percentile high + BTC bearish interaction. |
| Funding percentile | Move `WATCH -> PAPER_SIGNAL_CANDIDATE` only if a percentile state shows at least 100 samples and 10 distinct episodes, positive excess of at least 5 bps versus horizon baseline, win rate above 55%, nominal t-stat near or above 2, and a matching OOS slice that remains positive after outlier removal. |
| Funding acceleration | Move `REJECTED -> WATCH` only if a revised acceleration definition or interaction produces at least 100 samples and 10 episodes with positive excess of at least 5 bps, win rate above 55%, and no dependence on one tiny tail event. |
| Generic range sweep | Move `REJECTED -> WATCH` only if the setup is rebuilt with HYPE-specific context such as liquidation clusters, OI collapse, funding reset, or buyback-support context, then shows at least 30 candidate trades, PF above 1.20, positive average R, controlled drawdown, and no isolated one-trade dependence. |
| BTC regime | Move `WATCH -> PAPER_SIGNAL_CANDIDATE` only if regime-conditioned forward-return research or an untouched OOS backtest shows the real BTC/ETH regime improves expectancy and drawdown while also reaching strategy profitability or a clearly positive standalone return edge. |
| Liquidation clusters | Move `WATCH -> PAPER_SIGNAL_CANDIDATE` only after a clean no-lookahead liquidation dataset exists, clusters are labeled before price response, and at least 50 cluster events show positive mean return, win rate above 55%, baseline lift, and robust outlier-trimmed results. |
| Buyback intensity | Move `WATCH -> PAPER_SIGNAL_CANDIDATE` only after verified fee / Assistance Fund / buyback-flow data exists, the intensity metric is point-in-time, and at least 60 daily observations or an equivalent intraday proxy show positive forward-return lift after BTC regime adjustment. |

## Current Read

| Item | Current answer |
| --- | --- |
| Best proven component | BTC regime, because it improved PF, drawdown, expectancy, and net return versus the synthetic baseline even though the overall strategy remained unprofitable. |
| Highest-upside unproven component | Liquidation clusters, because HYPE-specific forced-flow context may explain sweeps and volatility better than standalone chart patterns, but no cluster model exists yet. |
| Most important action | Keep collecting liquidation, OI, and funding data until interaction research has enough point-in-time samples for real OOS validation. |
