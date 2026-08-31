# Phase 1B 15m Confirmation Fix

Date: 2026-05-27

Scope: final Phase 1B blocker fix only. No live trading was enabled, no order placement was added, and strategy identity was not changed.

## Fixed Blocker

The locked timeframe stack is now aligned across feed, signals, and backtest/runtime snapshot expectations:

- Execution: 5m
- Confirmation: 15m
- Trend: 1h
- Regime: 4h

## Changes

- Feed aggregation now includes 15m alongside 5m, 1h, and 4h.
- 15m candles persist through the existing candle table with `interval = "15m"`.
- Store candle query helpers already support arbitrary interval strings, so no store code change was required.
- Long signals now require 15m confirmation that does not reject the breakout and is aligned upward or above the short EMA.
- Short signals now require 15m confirmation that confirms/alines with breakdown and is aligned downward or below the short EMA.
- Optional 15m relative-volume confirmation is enforced when provided.
- Backtest signal snapshots now include all four layers: `execution_5m`, `confirmation_15m`, `trend_1h`, and `regime_4h`.

## Safety

- No order placement paths were touched.
- Live exchange/order methods still refuse by design.
- The dashboard remains read-only.

## Validation

Saved output: `logs/phase1b_15m_confirmation_fix_validation.txt`

The paper-mode dry-run blocker from `docs/PHASE_1B_FINAL_REVIEW.md` is resolved if compile, pytest, and healthcheck all pass.
