# Alpha Reality Check

Scope: research classification only. This document does not create signals, change strategy, change risk, enable trading, or place orders.

Generated: `2026-06-02 UTC`

## Classification Key

| Class | Meaning |
| --- | --- |
| PROVEN | Robust in-sample and out-of-sample evidence, beats baselines, survives robustness checks, and has enough samples for paper promotion. |
| PROMISING | Evidence improves strategy quality or shows plausible edge, but is not yet robust enough to promote alone. |
| INSUFFICIENT_DATA | Thesis is still alive, but local data or sample size is not enough to judge. |
| FAILED | Tested with enough relevant evidence to show weak, negative, or non-robust edge under the current definition. |

## Reality Check

| Hypothesis | Reality classification | Basis |
| --- | --- | --- |
| OI divergence | FAILED | The prior in-sample price down / OI down 1h edge looked strong, but fresh OOS target rows are negative: n=21, mean -60.52 bps, win 19.05%, outlier-removed mean -76.42 bps, and it loses to unconditional and random baselines. |
| Funding + OI interaction | INSUFFICIENT_DATA | Best raw slice is price down / OI down + funding falling + funding percentile low at 1h, but it has only n=1. No requested interaction reached n >= 20. |
| Funding percentile | INSUFFICIENT_DATA | Low-percentile pockets are directionally interesting, but the strongest 4h slice has only n=14 and no OOS validation. Larger percentile samples do not clear the evidence gate. |
| Funding acceleration | FAILED | Adequately sampled acceleration slices are near baseline: strongest adequate slice is +10.00 bps at 4h with 51.1% win rate and t=+0.11. |
| BTC/ETH regime | PROMISING | Real BTC/ETH regime improved profit factor, max drawdown, expectancy, and net return versus synthetic regime, but the backtest remains unprofitable, so it is not proven. |
| Liquidation clusters | INSUFFICIENT_DATA | Storage exists, but `liquidation_events` has 0 rows. No cluster model or forward-return study exists yet. |
| Buyback intensity | INSUFFICIENT_DATA | No fee / Assistance Fund / buyback-flow series exists locally; `regime_history` has 0 rows. |
| Order-book imbalance | INSUFFICIENT_DATA | Book data flows through the feed, but book snapshots are not persisted for research; `Store.insert_book_snapshot` is currently a no-op placeholder. |

## Direct Answers

| Question | Answer |
| --- | --- |
| Highest-confidence alpha | BTC/ETH regime. It is not proven, but it has the cleanest evidence that quality improves versus a baseline. |
| Highest-upside alpha | Liquidation clusters. It has the highest expected ceiling because it can create HYPE-native cascade/reversion setups, but it currently has zero stored events. |
| Most likely dead end | Funding acceleration. It has enough samples to be informative and still shows almost no lift. |
| Best use of next 30 days of collection | Collect missing alpha datasets rather than tune existing failed slices: keep HYPE 5m/OI/funding continuous, refresh BTC/ETH regime candles, start liquidation-event collection, add fee/buyback-flow collection, and persist book snapshots if order-book imbalance remains on the board. |

## Read

No alpha is PROVEN. The current research stack should treat BTC/ETH regime as the only PROMISING context filter, downgrade standalone OI divergence and funding acceleration, and spend the next collection window on missing data with the highest upside, especially liquidation clusters.
