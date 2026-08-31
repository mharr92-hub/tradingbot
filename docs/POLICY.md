# Locked Direction Policy

Paper / research only. This document is enforced by `src/policy/`. Comments are not the gate.

## Direction rules (immutable)

| Asset | Allowed side | Forbidden |
| --- | --- | --- |
| BTC | LONG ONLY | No BTC shorts |
| HYPE | LONG ONLY | No HYPE shorts |
| ETH | NO TRADE | Reject any ETH signal |
| All other cryptos | SHORT ONLY, and only when `X_SIGNAL` is active | No altcoin longs. Without `X_SIGNAL` → no alt trade |

## Architecture

`REGIME → POSITIONING → FORCED FLOW/STRUCTURE → TRIGGER → RISK/EXECUTION`

Timeframes (unchanged): Execution 5m, Confirmation 15m, Trend 1h, Regime 4h.

5m/15m squeeze / volatility expansion is **timing only**, not the source of alpha.

## Split of concerns

| Layer | Role |
| --- | --- |
| Python | Source of truth for backtest, risk, OI/funding/liq/L2, walk-forward, execution **planning** |
| TradingView / Pine | Visual + price/volume overlay. Optional stub: `research/tradingview/` |
| Dual PF (Pine vs Python) | Valid **only** for price/volume ideas. OI/funding/liq/L2/buyback/`X_SIGNAL` = Python-only |
| TV webhooks | Must never bypass the Python risk engine. **No live webhook executor in this PR** |

## What already existed vs what actually gates

| Module | Existed? | Gated decisions before this PR? | Now |
| --- | --- | --- | --- |
| BTC/ETH 1h/4h candles + `cross_asset` | Yes | Used as 30% of a HYPE composite. Report: 0 entries rejected by a BTC hard gate | Hard `BTC_UP/CHOP/DOWN` in `src/policy/btc_regime.py` |
| `RegimeClassifier` | Yes | Composite score; CHOP could still long | Research books flat unless BTC_UP (longs) |
| `LongSignal` / `ShortSignal` | Yes | HYPE-only vol breakout; shorts allowed in BEAR | Isolated as `REJECTED_GENERIC` |
| Market quality (paper) | Yes, fail-closed | Paper planner only | Shared fail-closed gate also used by books |
| Direction policy | No | No | `src/policy/direction.py` + `Engine.build_plan` + paper planner |
| Live execution | Disabled (`run_live` refuses) | N/A | Still disabled |

## Rejected / do not resurrect

- Generic range sweep (PF ~0.31)
- Standalone OI divergence (failed expanded OOS)
- Generic symmetric long/short
- Funding-alone entries
- Data-mined N=1 buckets (funding+OI interaction)
- Promoting squeeze/volatility expansion as alpha source
- Synthetic HYPE-4h-as-BTC regime

See also `docs/ALPHA_REJECTED_IDEAS.md`.

## Paper-only / kill switch

- `config/settings.yaml` `mode: paper`
- `config/research_books.yaml` `live_execution: false`, `enabled_books: []`
- `src/cli/run_live.py` still refuses live orders
- `Engine.live_trading_enabled` remains `False`
- No broker autotrade. No TradingView webhook executor.

Evidence of edge (OOS PF, N, beat baselines after costs) is required before any live flag may be considered.
