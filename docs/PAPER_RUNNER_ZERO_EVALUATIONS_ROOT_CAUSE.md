# Paper Runner Zero-Evaluations Root-Cause Report

## Incident

The 60-minute paper run completed with:

- 0 market events
- 0 closed 5m candle events
- 0 signal evaluations
- 0 planned trades
- 124 reconnects
- 0 orders placed
- 0 runtime errors

Relevant files:

- `logs/paper_checkpoint_observation.log`
- `logs/paper_checkpoint_summary.md`
- `logs/paper_checkpoint.json`
- `src/cli/run_paper.py`
- `src/data/feed.py`
- `src/exchange/hl_client.py`
- `src/exchange/market_data.py`

## Root Cause

The run had an external market-data connectivity failure and an internal liveness/readiness gap.

External symptom:

- REST warmup failed before the WebSocket loop started.
- The WebSocket feed disconnected repeatedly before any subscription was logged.
- No `Subscribed to Hyperliquid channel` lines appeared.
- No market messages were received.

Internal gap:

- The paper runner only evaluates signals when `WSFeed` dispatches a closed `5m` candle.
- There is no fallback scheduler that polls REST candles when WebSocket streaming is unavailable.
- There is no minimum-data guard that fails a 60-minute run with 0 evaluations.
- Transport exception details are hidden because important fields are logged via `extra`, but the paper log formatter only prints `timestamp level logger message`.

Result:

The paper runner completed by duration timeout and returned success even though the feed never produced usable data.

## Full Market Data Path

1. `src/cli/run_paper.py::run(...)`
   - Applies DB migrations.
   - Runs paper order-safety assertions.
   - Calls `_warm_readonly_candles(...)`.
   - Inserts `paper_run_start`.
   - Calls `_run_feed_loop(...)`.

2. `src/cli/run_paper.py::_warm_readonly_candles(...)`
   - Creates `HyperliquidClient(mode=mode)`.
   - Wraps it in `MarketData`.
   - Calls `MarketData.candles("HYPE", "5m", start_ms, end_ms)`.
   - On failure logs only `Read-only warmup candles unavailable`.
   - Current log does not include the exception text in the message.

3. `src/cli/run_paper.py::_run_feed_loop(...)`
   - Creates `FeedConfig(mode=mode, aggregate_intervals=("5m", "15m", "1h", "4h"))`.
   - Creates `WSFeed(None, store, asset="HYPE", config=config)`.
   - Registers handlers for `trade`, `candle_close`, and `reconnect`.
   - Calls `feed.run_forever(["trades", "l2Book", "activeAssetCtx"])`.

4. `src/data/feed.py::WSFeed.run_forever(...)`
   - Opens `websockets.connect(self.ws_url, ping_interval=20, ping_timeout=20)`.
   - On successful connection calls `record_connect()`.
   - Calls `subscribe(...)`.
   - Processes messages in `async for raw_message in ws`.
   - On exception calls `record_disconnect(str(exc))`, dispatches `reconnect`, sleeps with backoff, and retries.

5. `src/data/feed.py::WSFeed.subscribe(...)`
   - Sends subscriptions for:
     - `trades`
     - `l2Book`
     - `activeAssetCtx`
   - Logs `Subscribed to Hyperliquid channel` after each successful send.
   - The failed run had no subscription logs, so failure happened before or during WebSocket connection setup, not after normal subscription.

6. `src/data/feed.py::WSFeed.handle_message(...)`
   - `subscriptionResponse` is logged only at debug level.
   - `trades` messages are parsed and aggregated.
   - `l2Book` updates midpoint/book state.
   - `activeAssetCtx` stores funding/OI.
   - `candle` messages are supported but not subscribed by the paper runner.

7. `src/data/feed.py::WSFeed._handle_trades_message(...)`
   - Parses trades.
   - Aggregates closed candles through `CandleAggregator`.
   - Persists closed candles through `Store.insert_candles(...)`.
   - Dispatches `candle_close` for each closed candle.

8. `src/cli/run_paper.py::on_candle(...)`
   - Counts closed candles by interval.
   - Only calls `_evaluate_latest_candle(...)` when interval is `5m`.

9. `src/cli/run_paper.py::_evaluate_latest_candle(...)`
   - Reads persisted `5m` candles from SQLite.
   - Requires at least 60 candles.
   - Builds features and timeframe-stack snapshots from `5m` candle history.
   - Evaluates long/short signals.
   - Journals corrected confidence telemetry.

## Reconnect And Heartbeat Findings

Current reconnect handling works mechanically, but observability is too weak.

- `record_disconnect(str(exc))` stores the exception string in `ReconnectState.last_error`.
- The log line uses `extra={"attempts": attempts, "error": error}`.
- The configured `FileHandler` formatter does not print `extra`, so the actual exception is absent from `logs/paper_checkpoint_observation.log`.
- `WSFeed.is_healthy()` and `last_message_age_s()` exist, but the paper runner does not use them for health gating.
- There is no periodic heartbeat summary in the paper checkpoint beyond summary counters.

## Why 0 Evaluations Happened

Evaluations require this chain:

WebSocket connect -> subscribe -> receive trades -> aggregate closed 5m candle -> persist candle -> dispatch `candle_close` -> `_evaluate_latest_candle`.

The failed run broke at the first step:

- REST warmup failed.
- WebSocket connect never reached successful subscription logs.
- No trades arrived.
- No candles were persisted.
- No `candle_close` event fired.
- `_evaluate_latest_candle` was never called.

## Exact Code Changes Required

### 1. Make transport failures visible

File: `src/data/feed.py`

Change `record_disconnect(...)` so the exception appears in the message, not only in `extra`:

```python
logger.warning(
    "Hyperliquid market data feed disconnected: attempts=%s error=%s",
    attempts,
    error,
    extra={"attempts": attempts, "error": error},
)
```

Add connection attempt/success logs:

```python
logger.info("Connecting Hyperliquid WS url=%s asset=%s channels=%s", self.ws_url, self.asset, channels)
...
logger.info("Hyperliquid WS connected url=%s asset=%s", self.ws_url, self.asset)
```

Make subscription responses visible at info level during paper observations:

```python
logger.info("Hyperliquid subscription response: %s", data)
```

### 2. Make REST warmup failures visible

File: `src/cli/run_paper.py`

Change `_warm_readonly_candles(...)` warning to include the error string in the message:

```python
logger.warning("Read-only warmup candles unavailable: %s", exc, extra={"error": str(exc)})
```

### 3. Add a minimum-data guard

File: `src/cli/run_paper.py`

At the end of `run(...)`, before choosing success status, mark long enough zero-data runs as failed:

```python
if duration >= 3600 and summary.candle_events < 12:
    summary.errors.append(
        f"insufficient_market_data: candle_events={summary.candle_events}, required=12"
    )
```

This guarantees a 60-minute run cannot be reported as successful with 0 evaluations.

### 4. Add REST candle fallback scheduler

File: `src/cli/run_paper.py`

Add a fallback task inside `_run_feed_loop(...)` that polls REST `5m` candles every 60 seconds or at the next 5m boundary. It should:

- Use `MarketData(HyperliquidClient(mode=mode)).candles("HYPE", "5m", start_ms, end_ms)`.
- Insert returned candles into SQLite with `store.insert_candles(...)`.
- Track the latest closed `5m` candle timestamp evaluated.
- Call `_evaluate_latest_candle(...)` once per newly closed `5m` candle.
- Journal/log fallback use so WebSocket outages are visible.

Pseudo-shape:

```python
async def _run_feed_loop(...):
    feed_task = asyncio.create_task(feed.run_forever([...]))
    fallback_task = asyncio.create_task(_rest_candle_fallback_loop(store, summary, duration_seconds, mode))
    try:
        await asyncio.sleep(duration_seconds)
    finally:
        fallback_task.cancel()
        await feed.stop()
        feed_task.cancel()
```

```python
async def _rest_candle_fallback_loop(store, summary, duration_seconds, mode):
    market_data = MarketData(HyperliquidClient(mode=mode))
    last_evaluated_open_ts = store.query_last_candle("HYPE", "5m").open_ts_ms if present else 0
    while running:
        candles = market_data.candles("HYPE", "5m", start_ms, end_ms)
        inserted = store.insert_candles(candles)
        for closed in new closed 5m candles:
            if closed.open_ts_ms > last_evaluated_open_ts:
                summary.candle_events += 1
                summary.candles_by_interval["5m"] += 1
                _evaluate_latest_candle(store, summary)
                last_evaluated_open_ts = closed.open_ts_ms
        await asyncio.sleep(60)
```

This does not change strategy logic. It only gives the existing evaluator a second read-only market-data path.

### 5. Subscribe to native candles as an additional backup

File: `src/cli/run_paper.py`

Set `native_candle_intervals=("5m",)` in `FeedConfig`, and include `"candle"` in the paper runner channels:

```python
config = FeedConfig(
    mode=mode,
    aggregate_intervals=("5m", "15m", "1h", "4h"),
    native_candle_intervals=("5m",),
)
...
feed.run_forever(["trades", "l2Book", "activeAssetCtx", "candle"])
```

This gives the paper runner a direct closed-candle stream in addition to trade aggregation.

### 6. Add checkpoint health fields

File: `src/cli/run_paper.py`

Add fields to `PaperRunSummary` and checkpoint payload:

- `last_market_event_ts_ms`
- `last_candle_event_ts_ms`
- `last_reconnect_error`
- `market_data_source_counts`
- `feed_healthy`
- `last_message_age_s`

This makes a checkpoint able to answer “alive but starved” versus “healthy and evaluating.”

## Logs To Add

Add these exact log events:

- `Paper warmup candle request start: asset=HYPE interval=5m start_ms=... end_ms=...`
- `Paper warmup candle request complete: returned=... inserted=...`
- `Read-only warmup candles unavailable: <exception>`
- `Connecting Hyperliquid WS url=... asset=HYPE channels=[...]`
- `Hyperliquid WS connected url=... asset=HYPE`
- `Subscribed to Hyperliquid channel: <payload>`
- `Hyperliquid subscription response: <data>`
- `Hyperliquid market data feed disconnected: attempts=N error=<exception>`
- `REST candle fallback poll start: start_ms=... end_ms=...`
- `REST candle fallback poll complete: returned=N inserted=N evaluated=N`
- `Paper no-data guard failed: duration=3600 candle_events=0 reconnects=124 last_error=<...>`

## Tests To Add

1. `tests/integration/test_feed.py`
   - Mock `websockets.connect` to raise a connection error.
   - Assert the disconnect log message includes the error text.

2. `tests/unit/test_paper_runner.py`
   - Simulate a 60-minute summary with fewer than 12 `candle_events`.
   - Assert the paper run is marked failed with `insufficient_market_data`.

3. `tests/unit/test_paper_runner.py`
   - Mock REST candle fallback returning new closed 5m candles.
   - Assert `_evaluate_latest_candle(...)` is called once per new candle.

4. `tests/integration/test_feed.py`
   - Assert `FeedConfig(native_candle_intervals=("5m",))` produces candle subscription payloads.

## Verification Plan

After implementing the above:

1. Compile and tests:

```powershell
uv run python -m compileall src tests scripts
uv run pytest tests/ -v
```

2. Run a controlled 10-minute probe:

```powershell
uv run python -m src.cli.run_paper `
  --duration-seconds 600 `
  --mode mainnet `
  --log-path logs/paper_feed_probe.log `
  --summary-path logs/paper_feed_probe_summary.md `
  --checkpoint-path logs/paper_feed_probe_checkpoint.json
```

Expected:

- Warmup either succeeds or logs exact exception.
- WebSocket connection either subscribes or logs exact exception.
- If WebSocket is down but REST works, REST fallback persists/evaluates closed 5m candles.
- If both REST and WebSocket are down, the run ends with an explicit `insufficient_market_data` error.

3. Run a 60-minute validation:

```powershell
uv run python -m src.cli.run_paper `
  --duration-seconds 3600 `
  --mode mainnet `
  --log-path logs/paper_feed_60m_validation.log `
  --summary-path logs/paper_feed_60m_validation_summary.md `
  --checkpoint-path logs/paper_feed_60m_validation_checkpoint.json
```

Pass criteria:

- `orders_placed == 0`
- Either `candle_events >= 12` and confidence telemetry exists, or the run fails clearly with `insufficient_market_data`
- Log contains exact connection failure details if reconnects occur
- Checkpoint includes current market-data health fields

## Conclusion

The strategy did not fail to evaluate because of confidence telemetry or signal logic. It failed to evaluate because the market-data ingestion chain never reached a usable connected/subscribed state, and the paper runner had no fallback scheduler or minimum-data guard.

The exact immediate cause of the transport outage cannot be proven from the current log because exception details were not written into the message. The next code change should therefore be observability plus liveness gating, followed by REST/native-candle fallback so a 60-minute paper run either produces evaluations or fails loudly with the real market-data error.
