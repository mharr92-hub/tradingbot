# TradingView dual-backtest (price/volume only)

Python is the source of truth for fills, costs, OI, funding, liquidations, L2, risk, net basket R>3, and walk-forward. Live stays **OFF**. No webhook executor.

Pine here is the **1h-trend / 15m-trade** overlay (`stack: htf_1h_exec_15m`). Do **not** fake liquidation flip, OI, funding, or ALT_SHORT in Pine. Dual PF is comparable **only** for this price stack.

Frozen parameters: [`parameters.json`](parameters.json) (copied next to each `strategy.pine`). Leave script inputs at defaults (`stack`, `trend`, `commission_pct=0.045`, `slippage_ticks=0`).

| Folder | Chart |
| --- | --- |
| `BTC_Long_1h15m/strategy.pine` | BTC 15m |
| `HYPE_Long_1h15m/strategy.pine` | HYPE 15m |

Long only. No BTC/HYPE shorts. ETH is NO TRADE. 5m is not a gate.

## Exact Strategy Tester steps

1. Open TradingView. Set the chart to **BTC** (or **HYPE**) and timeframe **15 minutes**.
2. Pine Editor → paste the matching `strategy.pine` → **Add to chart**.
3. Open **Strategy Tester**.
4. Enable **Deep Backtesting**. Pick the date range you will also use in Python.
5. Confirm inputs: `commission_pct` **0.045** (HL taker-ish, default on), `slippage_ticks` **0** (raise here or in Tester if you want a buffer). Do not change `stack` / `trend`.
6. Run. **Export** → list of trades → save `trades.csv` (`symbol,side,entry_time,exit_time,entry_price,exit_price` at minimum).
7. Compare PF to Python **only** for this 1h EMA + 15m entry price stack. Liquidation flip / ALT_SHORT stay Python-only.

## What Pine matches vs what it cannot

- 1h trend: EMA20 > EMA50 and close ≥ EMA20 (Python `trend_1h_up` / `price > h1_ema20 > h1_ema50`).
- 15m trade: close ≥ EMA20 and continuation or reclaim; rel vol ≥ 1.0. Not a 5m gate.
- Stop: nearer of last 15m swing low and last 1h swing low, frozen at entry, **never widened**.
- Three TPs: `qty_percent` 40/35/25 at 1.5R / 3R / 5R. If TV treats percents as remaining-position, net basket R may be **< 3**. Python remains the RR>3 gate.
- Python 3-entry ladder 40/35/25 is **not** replicated; Pine uses one fill at bar close (`process_orders_on_close=true`).
- `request.security(..., lookahead_off)`. No future bars.
