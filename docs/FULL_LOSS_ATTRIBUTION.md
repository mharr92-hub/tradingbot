# Full Loss Attribution

Scope: research only. No strategy tuning, risk changes, new signals, or trading changes. This report attributes profit/loss across the requested dimensions.

## Data reality check (read first)

- Total trades: **14**. Closed: **0**. Open: **14**.
- **There are zero closed trades.** Realized PnL, R-multiples, fees, slippage, and funding_paid are unrecorded for every trade. A *realized* loss attribution is therefore impossible. Everything below is **mark-to-market (unrealized)** at a single late price.
- Mark price (latest 5m close): **72.76**. Realized PnL total: **+0.00**. Unrealized PnL total: **+1309.21**.
- Marking open shorts at a local high overstates their loss versus an unknown settled outcome; with no exit logic recorded, we cannot know where risk would have closed them.
- Sample is tiny and regime-skewed (a few days, STRONG_BULL dominant). Treat every number as directional, not statistical.

## 1. By regime

| Bucket | Trades | Wins | Win rate | Total PnL | Mean PnL |
| --- | ---: | ---: | ---: | ---: | ---: |
| BEAR | 3 | 0 | 0% | -337.77 | -112.59 |
| BULL | 1 | 1 | 100% | +41.43 | +41.43 |
| STRONG_BULL | 10 | 10 | 100% | +1605.54 | +160.55 |

## 2. By side

| Bucket | Trades | Wins | Win rate | Total PnL | Mean PnL |
| --- | ---: | ---: | ---: | ---: | ---: |
| short | 3 | 0 | 0% | -337.77 | -112.59 |
| long | 11 | 11 | 100% | +1646.97 | +149.72 |

## 3. By BTC regime

| Bucket | Trades | Wins | Win rate | Total PnL | Mean PnL |
| --- | ---: | ---: | ---: | ---: | ---: |
| btc_eth_weak | 3 | 0 | 0% | -337.77 | -112.59 |
| btc_unknown | 11 | 11 | 100% | +1646.97 | +149.72 |

## 4. By OI divergence state

| Bucket | Trades | Wins | Win rate | Total PnL | Mean PnL |
| --- | ---: | ---: | ---: | ---: | ---: |
| oi_flat_or_falling | 3 | 0 | 0% | -337.77 | -112.59 |
| oi_rising | 11 | 11 | 100% | +1646.97 | +149.72 |

## 5. By funding state

| Bucket | Trades | Wins | Win rate | Total PnL | Mean PnL |
| --- | ---: | ---: | ---: | ---: | ---: |
| funding_not_captured | 14 | 11 | 79% | +1309.21 | +93.51 |

## 6. By trigger type

| Bucket | Trades | Wins | Win rate | Total PnL | Mean PnL |
| --- | ---: | ---: | ---: | ---: | ---: |
| breakdown_short | 3 | 0 | 0% | -337.77 | -112.59 |
| squeeze_release_long | 11 | 11 | 100% | +1646.97 | +149.72 |

## 7. By time of day (UTC hour)

| Bucket | Trades | Wins | Win rate | Total PnL | Mean PnL |
| --- | ---: | ---: | ---: | ---: | ---: |
| 17:00 | 1 | 0 | 0% | -117.99 | -117.99 |
| 22:00 | 1 | 0 | 0% | -113.55 | -113.55 |
| 23:00 | 1 | 0 | 0% | -106.23 | -106.23 |
| 19:00 | 1 | 1 | 100% | +41.43 | +41.43 |
| 16:00 | 1 | 1 | 100% | +57.62 | +57.62 |
| 20:00 | 1 | 1 | 100% | +63.54 | +63.54 |
| 08:00 | 1 | 1 | 100% | +201.32 | +201.32 |
| 15:00 | 3 | 3 | 100% | +221.98 | +73.99 |
| 06:00 | 1 | 1 | 100% | +276.55 | +276.55 |
| 07:00 | 3 | 3 | 100% | +784.54 | +261.51 |

## 8. Worst trades (showing 14 of 14)

| # | Side | Entry | Ret % | PnL | Kind | Regime | Trigger | OI | BTC |
| ---: | --- | --- | ---: | ---: | --- | --- | --- | --- | --- |
| 1 | short | 2026-05-27 17:40 | -23.4% | -117.99 | unrealized | BEAR | breakdown_short | oi_flat_or_falling | btc_eth_weak |
| 2 | short | 2026-05-27 22:55 | -25.4% | -113.55 | unrealized | BEAR | breakdown_short | oi_flat_or_falling | btc_eth_weak |
| 3 | short | 2026-05-27 23:35 | -26.2% | -106.23 | unrealized | BEAR | breakdown_short | oi_flat_or_falling | btc_eth_weak |
| 13 | long | 2026-05-31 19:55 | +5.0% | +41.43 | unrealized | BULL | squeeze_release_long | oi_rising | btc_unknown |
| 12 | long | 2026-05-29 16:40 | +8.8% | +57.62 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 11 | long | 2026-05-29 15:30 | +9.9% | +60.96 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 14 | long | 2026-05-31 20:05 | +4.8% | +63.54 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 10 | long | 2026-05-29 15:15 | +10.7% | +74.05 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 9 | long | 2026-05-29 15:10 | +12.1% | +86.97 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 8 | long | 2026-05-29 08:00 | +15.5% | +201.32 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 7 | long | 2026-05-29 07:45 | +15.9% | +237.06 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 6 | long | 2026-05-29 07:15 | +16.4% | +273.47 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 5 | long | 2026-05-29 07:10 | +16.8% | +274.00 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 4 | long | 2026-05-29 06:50 | +17.2% | +276.55 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |

## 9. Best trades (showing 14 of 14)

| # | Side | Entry | Ret % | PnL | Kind | Regime | Trigger | OI | BTC |
| ---: | --- | --- | ---: | ---: | --- | --- | --- | --- | --- |
| 4 | long | 2026-05-29 06:50 | +17.2% | +276.55 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 5 | long | 2026-05-29 07:10 | +16.8% | +274.00 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 6 | long | 2026-05-29 07:15 | +16.4% | +273.47 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 7 | long | 2026-05-29 07:45 | +15.9% | +237.06 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 8 | long | 2026-05-29 08:00 | +15.5% | +201.32 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 9 | long | 2026-05-29 15:10 | +12.1% | +86.97 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 10 | long | 2026-05-29 15:15 | +10.7% | +74.05 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 14 | long | 2026-05-31 20:05 | +4.8% | +63.54 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 11 | long | 2026-05-29 15:30 | +9.9% | +60.96 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 12 | long | 2026-05-29 16:40 | +8.8% | +57.62 | unrealized | STRONG_BULL | squeeze_release_long | oi_rising | btc_unknown |
| 13 | long | 2026-05-31 19:55 | +5.0% | +41.43 | unrealized | BULL | squeeze_release_long | oi_rising | btc_unknown |
| 3 | short | 2026-05-27 23:35 | -26.2% | -106.23 | unrealized | BEAR | breakdown_short | oi_flat_or_falling | btc_eth_weak |
| 2 | short | 2026-05-27 22:55 | -25.4% | -113.55 | unrealized | BEAR | breakdown_short | oi_flat_or_falling | btc_eth_weak |
| 1 | short | 2026-05-27 17:40 | -23.4% | -117.99 | unrealized | BEAR | breakdown_short | oi_flat_or_falling | btc_eth_weak |

## Findings

- **Biggest loss driver:** breakdown_short — breakdown_short (n=3, pnl -337.77, win 0%).
- **Biggest drawdown source:** breakdown_short (the short sleeve).
- **Most profitable condition:** squeeze_release_long — squeeze_release_long (n=11, pnl +1646.97, win 100%).
- **Least profitable condition:** breakdown_short.
- **First hypothesis worth testing:** The short sleeve (breakdown_short) is the entire loss source while the long sleeve (squeeze_release_long) carries the book. Test whether counter-trend shorts have negative expectancy on HYPE versus the buyback-supported uptrend.

## Returned summary

1. Biggest loser: trade #1 short (unrealized -117.99, -23.4%, trigger=breakdown_short, regime=BEAR)
2. Biggest winner: trade #4 long (unrealized +276.55, +17.2%, trigger=squeeze_release_long, regime=STRONG_BULL)
3. First candidate for removal: breakdown_short (n=3, pnl -337.77, win 0%)
4. First candidate for enhancement: squeeze_release_long (n=11, pnl +1646.97, win 100%)
5. Next exact step: capture trade lifecycle (exits, realized_pnl, r_multiple, fees, slippage, funding_paid) AND funding/OI state at entry — funding is not captured on any trade — so a realized, statistically meaningful attribution becomes possible. Until then this is an unrealized snapshot of a handful of open positions.
