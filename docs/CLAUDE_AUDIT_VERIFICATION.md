# Claude Audit Verification

Scope: verify the eight requested Claude audit findings against the current codebase. No code, strategy, risk, or execution behavior was changed.

Note: no dedicated `CLAUDE_AUDIT*` source artifact was present in the repository, so this document verifies the eight findings named in the request.

## Findings

| # | Finding | Verdict | Evidence | Verification |
|---|---|---|---|---|
| 1 | `metrics.py` completeness | TRUE | `src/journal/metrics.py:9`, `src/journal/metrics.py:11`, `src/journal/metrics.py:33`, `src/journal/metrics.py:39`, `src/journal/metrics.py:51`, `src/journal/metrics.py:55` | The journal metrics module is still placeholder-only: exported functions contain TODO/ellipsis bodies. A separate backtest-only `compute_metrics` exists in `src/backtest/engine.py:212`, but that does not complete `src/journal/metrics.py`. |
| 2 | BTC/ETH alignment implementation | PARTIALLY TRUE | `src/indicators/regime.py:31`, `src/indicators/regime.py:32`, `src/indicators/regime.py:125`, `src/indicators/regime.py:129`, `src/indicators/regime.py:131`, `src/backtest/vbt_signals.py:109`, `src/backtest/vbt_signals.py:122`, `src/backtest/vbt_signals.py:123`, `src/data/backfill.py:26`, `src/data/backfill.py:28` | The classifier has BTC/ETH input fields and an alignment score, but the current paper/backtest feature path proxies both BTC and ETH trend from HYPE 4h close vs HYPE 4h EMA. The BTC/ETH backfill path remains TODO. |
| 3 | Spread/slippage/funding fail-open behavior | TRUE | `src/signals/filters.py:81`, `src/signals/filters.py:85`, `src/signals/filters.py:99`, `src/signals/filters.py:105`, `src/signals/filters.py:161`, `src/signals/filters.py:165`, `src/backtest/vbt_signals.py:201`, `src/backtest/vbt_signals.py:202`, `src/backtest/vbt_signals.py:203` | Signal filters explicitly return `True` when spread, slippage, or funding is missing. The current backtest/paper signal snapshot sets those fields to `None`, so the signal layer passes unknown market-quality inputs. |
| 4 | `RiskCaps` integration | PARTIALLY TRUE | `src/risk/caps.py:33`, `src/risk/caps.py:46`, `src/cli/run_paper.py:613`, `src/cli/run_paper.py:622`, `src/execution/engine.py:84`, `src/execution/engine.py:100`, `src/cli/run_live.py:8` | `RiskCaps` exists and paper planning calls it, but the paper runner uses synthetic zeroed stats. The execution engine only stores an injected `risk_caps` reference; live trading is disabled and there is no live account/stat integration. |
| 5 | `VolBudget` integration | TRUE | `src/risk/vol_budget.py:18`, `src/risk/vol_budget.py:50`, `src/risk/vol_budget.py:62`, `src/data/store.py:38`, `src/execution/engine.py:85`, `src/execution/engine.py:101`, `src/cli/run_paper.py:677` | `VolBudget` and persistence exist, but runtime planning does not call `check`, `can_take`, or `commit`. Paper trades persist `vol_contrib: 0.0`, which confirms the budget is not enforcing entries. |
| 6 | `KillSwitch` integration | TRUE | `src/risk/kill_switch.py:8`, `src/risk/kill_switch.py:86`, `src/execution/engine.py:86`, `src/execution/engine.py:102`, `src/signals/filters.py:99`, `src/signals/filters.py:105` | `KillSwitch` exists and can evaluate spread/slippage/latency/heartbeat/gap/liquidation checks, but the runner and engine do not call `any_tripped`. The signal `precheck_ok` is not equivalent because missing slippage passes. |
| 7 | Dynamic risk multiplier usage | PARTIALLY TRUE | `src/risk/sizing.py:72`, `src/risk/sizing.py:75`, `src/risk/sizing.py:118`, `src/risk/sizing.py:119`, `src/cli/run_paper.py:641`, `PHASE_1B_PLAN.md:82` | The multiplier function exists and `atr_position_size` applies it, but paper planning passes `profit_factor=None`, which always selects defensive mode. The planned rolling PF source is still not wired into runtime sizing. |
| 8 | `strategy.yaml` vs `regime.py` divergence | TRUE | `config/strategy.yaml:43`, `config/strategy.yaml:48`, `config/strategy.yaml:49`, `config/strategy.yaml:50`, `config/strategy.yaml:53`, `config/strategy.yaml:54`, `src/indicators/regime.py:172`, `src/indicators/regime.py:236`, `src/indicators/regime.py:238`, `src/indicators/regime.py:240`, `src/indicators/regime.py:249`, `src/indicators/regime.py:251` | Regime weights happen to match the YAML today, but the code hard-codes them instead of reading config. More importantly, thresholds diverge: YAML uses strong bull 72, bull 52, chop/bear 32, BTC drawdown -0.04, and HYPE liquidation cluster 6M; code uses 75, 55, 35, -0.05, and 10M. |

## Risk Ranking

Highest-risk issue: spread/slippage/funding fail-open behavior combined with unused `KillSwitch`. This can allow planned trades when market-quality telemetry is unknown.

Lowest-effort highest-value fix: add a paper/live planning gate that refuses planned trades when required market-quality fields are missing or when `KillSwitch.any_tripped(...)` returns a reason, journaling the block as market-data/risk rejection.

Next exact implementation step: implement a fail-closed market-quality gate immediately before `_plan_trade` creates an execution plan, using available funding/spread/slippage/book telemetry and preserving `orders_placed = 0` in paper mode.
