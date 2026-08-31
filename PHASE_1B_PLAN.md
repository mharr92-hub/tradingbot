# Phase 1B Implementation Plan

**Status:** Post-Phase-1A (bootable scaffold complete)  
**Date:** 2026-05-26  
**Goal:** Implement core runtime in correct dependency order (data-first, not execution-first)

---

## Strategy Identity

- Asset scope: HYPE only; no asset rotation.
- Execution engine: 5m volatility breakout/scalp-intraday strategy.
- Confirmation filter: 15m.
- Trend filter: 1h.
- Regime filter: 4h.
- Holding style: scalp/intraday; expected holds are minutes to 12 hours.
- Entries: market orders, with explicit spread/depth/slippage sensitivity.
- Exits: limit and trigger orders where applicable.
- Macro/event risk: reduce computed position size by 50%.
- Personality: aggressive, accepts larger swings and more frequent trades.
- Shorts: active only in bearish/risk-off conditions, with smaller size and lower risk.

---

## Strategic Principle

> "Execution without data is undefined behavior."

The temptation is to implement `execution.engine.py` first (the "main loop"). This is **wrong**.

Instead: **Data layer first. Then consume the data. Then execute.**

Correct dependency order:
```
SQLite ← foundation
   ↓
WebSocket feed ← live market data
   ↓
Indicators ← compute on market data
   ↓
Regime classifier ← classify regime from indicators
   ↓
Risk engine ← size positions based on regime
   ↓
Signal engine ← generate entries/exits
   ↓
Execution engine ← place orders on signals
   ↓
Dashboard ← display state
   ↓
Backtest ← validate strategy
```

**Not this:**
```
Execution engine ← "what data?"
   ↓
¯\_(ツ)_/¯
```

---

## Phase 1B Roadmap (10 Steps)

### Step 1: SQLite Data Layer

**Module:** `src/data/store.py`

**What:** Single SQLite gateway, WAL mode, crash-safe.

**Functions:**
- `__init__(db_path)` — open conn, set PRAGMA, register types
- `insert_candle(asset, interval, ohlcv)` — store OHLCV data
- `insert_trade(asset, side, entry_ts, entry_price, size, ...)` — store trade record
- `insert_order(oid, cloid, side, size, status, ...)` — store order
- `insert_journal(event, reason, snapshot_json)` — store event log
- `query_candles(asset, interval, start_ms, end_ms)` → list[dict]
- `query_last_candle(asset, interval)` → dict
- `query_open_position(asset)` → dict or None
- `query_open_orders(asset)` → list[dict]
- `query_trades(asset, limit=100)` → list[dict]
- `get_rolling_pf(lookback_trades=50)` → float (for dynamic risk scaling)

**Test:** Can store and retrieve candles, orders, trades without errors.

**Blocks:** Everything else (all queries depend on Store).

---

### Step 2: Market Data Feed

**Module:** `src/data/feed.py`

**What:** Hyperliquid WebSocket subscriber, auto-reconnect, health check.

**Functions:**
- `__init__(client, store, asset)` — hold connections, last_message_ts
- `subscribe(channels)` → subscribe to l2Book, trades, candles
- `register_handler(channel, handler)` → attach callback
- `run_forever()` → main loop (reconnect with backoff)
- `last_message_age_s()` → float (seconds since last msg)
- `is_healthy()` → bool

**Callbacks populate Store:**
- On candle close → insert_candle()
- On trade tick → store updates
- On order fill → journal entry

**Test:** Feed can subscribe, receive messages, store candles without error.

**Blocks:** Indicators, signals, execution (all read candles from Store).

---

### Step 3: Hyperliquid Wrapper

**Module:** `src/exchange/hl_client.py`

**What:** Thin wrapper over hyperliquid-python-sdk Info + Exchange with retry.

**Functions:**
- `__init__(wallet_address, api_secret, mode)` → select base URL, build clients
- `@property info` → Info client (read-only, market data)
- `@property exchange` → Exchange client (auth, order placement)
- `reconnect()` → reset HTTP session after outage
- `is_healthy()` → cheap call to verify liveness

**Modules to implement alongside:**
- `src/exchange/account.py` — Account info queries (balance, positions)
- `src/exchange/orders.py` — OrderManager (place, cancel, query, make_cloid)
- `src/exchange/market_data.py` — MarketData (candle history REST, depth)

**Test:** Can auth, call clearinghouseState, receive response.

**Blocks:** Feed (WebSocket connection), order placement, backfill.

---

### Step 4: Indicators

**Module:** `src/indicators/*.py`

**What:** Streaming indicator classes (stateful, update on each candle).

**Indicators:**
- `src/indicators/atr.py` — ATR (Wilder smoothing, period=14)
- `src/indicators/ema.py` — EMA (exponential moving average, periods=[20,50,200])
- `src/indicators/squeeze.py` — Squeeze detection (Bollinger + Keltner)
- `src/indicators/structure.py` — Price structure (swing highs/lows, breakout)
- `src/indicators/volume.py` — Volume analysis (MA, momentum)

**Each class:**
- `__init__(period or periods)` — init with empty state
- `update(ohlcv)` → push new bar, return current value
- `@property value` → current value (no push)

**Test:** Can init, push 100 bars, get sensible ATR/EMA values.

**Blocks:** Regime classifier (uses indicators), signals (uses indicators).

---

### Step 5: Regime Classifier

**Module:** `src/indicators/regime.py`

**What:** Multi-factor regime classification (composite score 0–100).

**Factors:**
1. **Structure** (40%) — Price above/below key levels (EMA20, EMA50, EMA200)
2. **BTC alignment** (30%) — HYPE vs BTC correlation, trend alignment
3. **Volume expansion** (20%) — Vol MA vs baseline, squeeze state
4. **Buyback signal** (10%) — Liquidation cascade, order book imbalance

**Output:**
- Score 0–100 (0=weak bear, 100=strong bull)
- Classification: STRONG_BULL (>75), BULL (55–75), CHOP (35–55), BEAR (<35)

**Persistence:** Store to `regime_history` table each bar.

**Test:** Classify 100 bars, output ranges 0–100, maps to enum correctly.

**Blocks:** Risk sizing, signals (both depend on regime).

---

### Step 6: Risk Engine

**Module:** `src/risk/*.py`

**What:** Position sizing, loss tracking, dynamic risk scaling.

**Components:**
- `src/risk/vol_budget.py` — Daily vol budget tracker (crash-safe, per-UTC-day)
  - `__init__(cfg, store)` → load or init daily bucket
  - `available()` → float (remaining budget today)
  - `use(notional)` → consume budget
  - `reset_if_new_day()` → reset at UTC midnight
- `src/risk/sizing.py` — Position size calculation
  - `compute_size(regime, risk_pct, entry_price, stop_price, vol_budget)` → size in contracts
- `src/risk/caps.py` — Risk cap enforcement
  - `check_daily_loss(pnl)` → bool (within cap?)
  - `check_leverage(size, price)` → bool (within max_leverage?)
  - `check_consecutive_losses(history)` → bool (within max_consec_losses?)
- `src/risk/dynamic.py` (new) — Dynamic risk scaling based on rolling PF
  - `compute_risk_multiplier(rolling_pf)` → 0.25–1.0 based on thresholds
  - `apply_multiplier(base_risk_pct, multiplier)` → scaled risk

**Test:** Can compute sizing, enforce caps, scale risk multiplier based on PF.

**Blocks:** Signals (depends on sizing).

---

### Step 7: Signal Engine

**Module:** `src/signals/*.py`

**What:** Entry and exit rules (pure functions, no I/O).

**Components:**
- `src/signals/filters.py` — Pre-flight checks
  - `spread_ok(bid, ask, max_bps)` → bool
  - `funding_ok(rate, threshold)` → bool
  - `depth_ok(orderbook, min_notional)` → bool
  - `parabolic_block_long(price_action, lookback)` → bool (prevent parabolic chasing)
- `src/signals/long_signal.py` — Long entry logic
  - `should_enter_long(regime, price, indicators, filters)` → (signal: bool, reason: str)
  - `should_exit_long(price, indicators, trade_state)` → (signal: bool, reason: str)
- `src/signals/short_signal.py` — Short entry logic (stricter than long)
  - `should_enter_short(regime, price, indicators, filters)` → (signal: bool, reason: str)
  - `should_exit_short(price, indicators, trade_state)` → (signal: bool, reason: str)

**Test:** Can generate signals with regime, indicators, price data; no ModuleNotFoundError.

**Blocks:** Execution engine (depends on signal generation).

---

### Step 8: Execution Engine

**Module:** `src/execution/*.py`

**What:** Main loop, order placement, trade lifecycle.

**Components:**
- `src/execution/engine.py` — Main loop
  - `async on_bar_close(bar)` → process candle, generate signal, place order
  - `async place_long(signal, regime, ...)` → size → preflight → market buy → place SL
  - `async place_short(signal, regime, ...)` → stricter sizing → short entry → SL
  - `async manage_open_position(position, regime)` → move-to-BE, trail, time-stop
- `src/execution/stops.py` — Stop-loss management
  - `compute_long_stop(entry_price, atr)` → stop price (ATR-weighted)
  - `compute_short_stop(entry_price, atr)` → stop price
  - `move_to_breakeven(current_price, entry_price, slippage_bps)` → move SL
  - `trail_stop(current_price, trail_atr, current_stop)` → trail SL up
- `src/execution/tp.py` — Take-profit ladder
  - `compute_tp_ladder(entry_price, r_multiple, levels)` → list[tp_price]
  - `manage_tp_exits(price, ladder, position)` → (exit_level, qty)
- `src/execution/reconcile.py` — Reconciliation with exchange
  - `reconcile_orders()` → sync orders, fix divergence
  - `reconcile_positions()` → sync positions, verify SL exists

**Test:** Can place orders, manage position, reconcile with exchange.

**Blocks:** Dashboard (depends on execution state), backtest (depends on engine logic).

---

### Step 9: Dashboard

**Module:** `src/dashboard/app.py` + `pages/*.py`

**What:** Read-only Streamlit UI for monitoring, metrics, settings.

**Pages:**
- `live.py` — Current position, recent trades, system state
- `backtest.py` — Walk-forward results, comparison (A vs B vs C)
- `journal.py` — Trade history, filters by date/outcome
- `metrics.py` — Profit factor, Sharpe, Sortino, max DD, win rate
- `settings.py` — Risk caps, regime thresholds, indicator params (read-only)
- `system_health.py` — Bot state, API latency, WebSocket age, heartbeat

**Data source:** Read from Store (SQLite) — all queries are read-only.

**Test:** Can start, load data from SQLite, render pages without error.

**Blocks:** Nothing (dashboard is read-only, doesn't block core).

---

### Step 10: Backtest

**Module:** `src/backtest/*.py`

**What:** Walk-forward optimizer using vectorbt + strategy logic.

**Locked timeframe stack:** 5m execution, 15m confirmation, 1h trend, 4h regime.

**Components:**
- `src/backtest/engine.py` — Wraps vectorbt with regime + signal logic
  - `run_backtest(config_name, start_ms, end_ms)` → Portfolio + metrics
- `src/backtest/costs.py` — Realistic cost model
  - `slippage_model(features)` → slippage_bps (dynamic based on vol)
  - `dynamic_size_from_atr(price, atr, risk_pct)` → size (same as live)
- `src/backtest/vbt_signals.py` — Convert strategy logic to vectorbt series
  - `long_signal_series(data, regime, indicators)` → (entries, exits) bool series
  - `short_signal_series(data, regime, indicators)` → (entries, exits) bool series
- `src/backtest/walk_forward.py` — Walk-forward optimizer
  - `optimize(configs, train_months, test_months)` → best_config

**Test:** Can backtest 1-year HYPE data, generate metrics, compare configs.

**Blocks:** Nothing (backtest is offline analysis).

---

## Implementation Sequence (Strict Order)

```
Week 1:
  1. src/data/store.py ← foundation
  2. src/data/feed.py ← live data
  3. src/exchange/hl_client.py + account.py + orders.py + market_data.py ← exchange API

Week 2:
  4. src/indicators/{atr,ema,squeeze,structure,volume}.py ← compute on candles
  5. src/indicators/regime.py ← classify regime

Week 3:
  6. src/risk/{vol_budget,sizing,caps}.py + dynamic.py ← size positions
  7. src/signals/{filters,long_signal,short_signal}.py ← generate signals

Week 4:
  8. src/execution/{engine,reconcile,stops,tp}.py ← main loop
  9. src/dashboard/pages/*.py ← monitoring UI
  10. src/backtest/{engine,costs,vbt_signals,walk_forward}.py ← offline analysis
```

---

## Dynamic Risk Scaling Model

**New:** config/settings.yaml now includes `dynamic_risk` section.

**Logic:**

At every N trades, compute rolling profit factor (last 50 trades):

```
rolling_pf = total_win / total_loss (if N >= 20 closed trades)
```

Map rolling_pf to risk multiplier:

| Rolling PF | Risk Multiplier | Risk % (BULL) |
|------------|-----------------|---------------|
| <1.3       | 0.25            | 0.1875%       |
| 1.3–1.5    | 0.50            | 0.375%        |
| 1.5–1.8    | 0.75            | 0.5625%       |
| >1.8       | 1.0             | 0.75%         |

**Scale down:** If max DD in period < -5R, drop multiplier by 50% (protection).

**Integration:**

1. `src/risk/sizing.py` calls `compute_risk_multiplier(rolling_pf)` → float
2. `position_size = base_size * risk_multiplier`
3. Multiplier updated every 5 closed trades
4. Dashboard displays current multiplier and rolling PF

**Benefit:** Not "10x leverage on day 1" but "earn 10x capital allocation through demonstrated performance."

---

## Key Decisions

### 1. Why SQLite First?
- All downstream modules query Store
- Without Store, you can't test indicators, risk, signals in isolation
- SQLite is simple, crash-safe, no DevOps burden

### 2. Why Feed Before Indicators?
- Indicators need live data to compute on
- Feed populates Store with candles
- Indicators read from Store

### 3. Why Regime Before Signals?
- Signals depend on regime (different entry rules per regime)
- Regime depends on indicators
- Don't implement signals until regime logic is solid

### 4. Why Risk Before Signals?
- Sizing depends on regime + risk caps
- Signals depend on sizing (can't place order if size is undefined)
- Risk engine is gatekeeper

### 5. Why Dashboard After Execution?
- Dashboard is read-only display
- Doesn't block anything
- Can be built in parallel or last

### 6. Why Backtest Last?
- Backtest is offline analysis
- Doesn't block live trading
- Can validate strategy after engine is working

---

## Validation Checkpoints

After each step, run:

```bash
uv run python -m compileall src
uv run ruff check src
uv run mypy src
```

Also: minimal test for each module (can store, retrieve, compute without error).

---

## Risk: What Can Go Wrong

**Most likely issues:**

1. **Circular imports** — Feed imports Store, Store imports Feed? → Refactor module boundaries.
2. **Missing WebSocket reconnect logic** — Feed crashes on first network blip → Implement backoff.
3. **SQLite locked** — Multiple writers race for lock → Use WAL mode, busy_timeout.
4. **Regime classifier undefined** — Returns NaN or None → Default to CHOP if data insufficient.
5. **Dynamic risk scaling breaks sizing** — Division by zero → Clamp multiplier [0.25, 1.0].

---

## Success Criteria

✅ Phase 1B is complete when:
- All 10 steps are implemented
- No ModuleNotFoundError on imports
- `python -m compileall src` passes
- `uv run ruff check src && mypy src` pass
- Can start bot on testnet, receive candles, compute indicators, place paper orders
- Dashboard shows live state from SQLite
- Backtest runs without error on 1-year HYPE data

---

**Next:** Implement Step 1 (SQLite Store) in Phase 1B-1.
