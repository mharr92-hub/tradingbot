# TradingView dual-backtest contract (stub)

Python is the source of truth for fills, costs, OI, funding, liquidations, L2, risk, and walk-forward.

TradingView / Pine is optional visualization and **price/volume** overlay only.

This folder does not contain a working Pine script. Do not add a webhook executor.

## Contract (if/when a Pine file is added)

1. Share the same `idea.yaml` / frozen parameters as the Python book (`config/strategy.yaml` + `config/research_books.yaml`).
2. Export `trades.csv` with at least: `symbol,side,entry_time,exit_time,entry_price,exit_price`.
3. Compare profit factor **only** for price/volume ideas (Book A/B trend+trigger without OI/funding/L2).
4. Dual PF is **not** an arbiter for OI, funding, liquidations, L2, buyback, or `X_SIGNAL` cross-sectional books. Those are Python-only.
5. Alerts must never bypass `src/policy/` or the Python risk engine. No live orders from this folder.
