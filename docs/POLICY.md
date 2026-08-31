# Locked Direction Policy

Paper / research only. This document is enforced by `src/policy/` and `src/v2/`. Comments are not the gate.

## Direction rules (immutable)

| Asset | Allowed side | Forbidden |
| --- | --- | --- |
| BTC | LONG ONLY | No BTC shorts |
| HYPE | LONG ONLY | No HYPE shorts |
| ETH | NO TRADE | Reject any ETH signal |
| All other cryptos | SHORT ONLY via `ALT_SHORT_XYZ` | No altcoin longs. Without V2 AND (incl. liquidation **flip**) → no alt trade |

Confidence cannot relax these flags (`config/v2.yaml` invariants).

## V2 mandatory AND (every trade)

On the default stack (`htf_1h_exec_15m` in `config/v2.yaml`): 1h trend alignment **and** 15m trade (structural confirmation **and** execution trigger; C1+C2 collapsed onto `confirmation_15m_ok`) **and** liquidation **flip** (not magnitude alone) **and** net weighted basket RR **> 3.0 after** fees/slippage/funding **and** structural SL before entry **and** data-quality pass.

4h is a **regime filter only** (BTC 4h+1h hard gate unchanged). 5m is **not** a mandatory gate (optional fill/chase). Missing 5m must not block a valid 1h/15m setup.

Sibling `stack: v2_5m` keeps the original 4h/1h/15m/5m machine (5m remains a gate) for ablation.

Missing any gate = NO TRADE with `RejectionReason` (`src/policy/rejection.py`).

Liquidation alone never triggers. Sequence is a chronological state machine; out-of-order or stale setups RESET.

## Architecture

`REGIME → POSITIONING → FORCED FLOW/STRUCTURE → TRIGGER → RISK/EXECUTION`

Timeframes (default `htf_1h_exec_15m`; do not invent extra strategies): 4h regime **filter**, 1h **trend**, 15m **the trade**, 5m optional fill/chase. Sibling `v2_5m` is the original 4h/1h/15m/5m machine for ablation.

5m/15m squeeze / volatility expansion is **timing only**, not the source of alpha.

State machines: see `docs/RESEARCH.md`.

## Split of concerns

| Layer | Role |
| --- | --- |
| Python | Source of truth for backtest, risk, OI/funding/liq/L2, walk-forward, execution **planning** |
| TradingView / Pine | Visual + price/volume overlay. Optional stub: `research/tradingview/` |
| Dual PF (Pine vs Python) | Valid **only** for price/volume ideas. OI/funding/liq/L2/buyback/`X_SIGNAL`/liq-flip = Python-only |
| TV webhooks | Must never bypass the Python risk engine. **No live webhook executor** |

## What already existed vs what actually gates

| Module | Existed? | Gated decisions before this PR? | Now |
| --- | --- | --- | --- |
| BTC/ETH 1h/4h candles + `cross_asset` | Yes | 30% of a HYPE composite | Hard `BTC_UP/CHOP/DOWN` + 1h trend (4h filter) |
| Direction policy | PR #1 | Engine + paper | Unchanged and still hard |
| X_SIGNAL crowding AND | PR #1 | Alt shorts | **Superseded** as a standalone: crowding remains a component; liquidation **flip** is mandatory |
| Liquidation collector | Yes | Collection only; not an entry | Adaptive percentile/z /OI /volume + location + reclaim/reject flip. Missing liq ≠ 0 |
| 3-entry / 3-TP / RR>3 / no SL widen | No | ATR TP ladder existed as planning helpers | V2 ladder + net basket R; Engine rejects SL widen and martingale |
| Live execution | Disabled | N/A | Still disabled |

## Rejected / do not resurrect

- Generic range sweep (PF ~0.31)
- Standalone OI divergence
- Generic symmetric long/short
- Funding-alone entries
- Data-mined N=1 buckets
- Promoting squeeze/volatility expansion as alpha
- Synthetic HYPE-4h-as-BTC regime
- Liquidation **magnitude** as a trigger (flip + location + reaction + HTF required)

## Paper-only / kill switch

- `config/settings.yaml` `mode: paper`, `live_execution: false`
- `config/research_books.yaml` / `config/v2.yaml` `live_execution: false`, `enabled_books: []`
- `src/cli/run_live.py` still refuses live orders
- `Engine.live_trading_enabled` remains `False`
- No broker autotrade. No TradingView webhook executor.
- Language: candidate / edge / EV. Never guaranteed / certain / 100%.

Evidence of OOS edge (beat baselines after costs, with N) is required before any live flag may be considered. In-sample PF > 1.5 is not enough for `SMALL_LIVE_READY`.
