# Long vs Short Attribution

Scope: research only. No strategy tuning, code changes, or trading. Goal: determine whether strategy failure is primarily caused by shorts.

## Data reality check (read first)

- Total trades: **14**, of which **closed: 0**. With zero closed trades, PnL is **mark-to-market** and R is a **mark-to-stop proxy**.
- **Perfect confounding.** In this sample every short is also BEAR regime, btc_eth_weak, oi_flat_or_falling, and a breakdown trigger; every long is the mirror. The 3 losers are the *same 3 trades* on every axis, so 'shorts hurt' cannot be statistically separated from 'BEAR/breakdown/weak-BTC hurt'. Side is a label on one cluster, not an isolated cause.
- Shorts: n=3. Marking open shorts at a local high (mark=72.76) maximizes their apparent loss versus an unknown settled exit.

## 1-2. Long sleeve vs Short sleeve

| Metric | Long | Short |
| --- | ---: | ---: |
| Count | 11 | 3 |
| Win rate | 100% | 0% |
| Profit factor | inf (no losers) | 0.00 |
| Expectancy (PnL/trade) | +149.72 | -112.59 |
| Average R (mark-to-stop) | 20.21 | -45.04 |
| Drawdown contribution (gross loss) | +0.00 | +337.77 |
| Avg hold (hours, time-open proxy) | 54.3 | 102.4 |
| Net PnL | +1646.97 | -337.77 |

- PF/expectancy/R/hold are all **unrealized**. Average hold is time-since-entry (no trade has closed), not a realized holding period. Long PF is undefined because the sample has **no losing longs**; short PF is 0 because the sample has **no winning shorts**.

## 3-4. Strategy simulations (filters over the same executed trades)

| Variant | Trades | PF | Drawdown proxy | Net return | Win rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| A. Current (long + short) | 14 | 4.88 | +337.77 | +1309.21 | 79% |
| B. Long-only | 11 | inf (no losers) | +0.00 | +1646.97 | 100% |
| C. Long-only + BTC regime filter | 11 | inf (no losers) | +0.00 | +1646.97 | 100% |
| D. Long-only + OI divergence (oi_rising) | 11 | inf (no losers) | +0.00 | +1646.97 | 100% |

- **B = C = D are identical** on this data: all 11 longs already satisfy the BTC-regime filter (none were flagged btc_eth_weak) and the OI filter (all oi_rising). The filters are non-binding here, so this sample cannot differentiate them — it only shows that removing shorts removes 100% of the (unrealized) loss.
- 'Drawdown proxy' = gross losing PnL (path-independent). True max drawdown needs a time-ordered realized equity curve, which does not exist without exits.

## Returned summary

1. Long PF: inf (no losers)
2. Short PF: 0.00
3. Long-only PF: inf (no losers)
4. Long-only drawdown: +0.00 (mark-to-market; no losing longs in sample)
5. Are shorts hurting performance: **YES** (they are 100% of unrealized loss — but confounded and unrealized; see reality check).
6. Should shorts be disabled in paper: **NO** — keep shorts enabled in PAPER. The entire short evidence base is 3 never-closed trades marked at a local high in one bull window; that is not grounds to disable a sleeve, and disabling it ends collection of the closed short trades needed to actually measure short PF.
7. Next exact step: Fix the trade lifecycle so positions CLOSE and realized_pnl/r_multiple/fees/funding record, then accumulate closed shorts across non-bull regimes until short PF is measurable (target >= ~20-30 closed shorts). Only then decide on disabling shorts.
