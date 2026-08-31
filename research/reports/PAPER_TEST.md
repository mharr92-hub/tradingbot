# Paper test — 2026-08-31

Live execution: **OFF**. No orders. `data/hype.db` is **not in this checkout** (`data/*` is gitignored; only `data/.gitkeep`).

Do **not** treat zeros as a measured edge. PF is reported as the engine's empty-sample value `0.0` when N=0. That is not a backtest result.

## 1. Full test suite

```
uv run pytest -q
```

**227 passed**, exit 0. Log: `research/reports/pytest.txt`.

## 2. Historical SQLite path (source of truth)

Database file does not exist: `/workspace/data/hype.db`.

### `uv run -m src.cli.run_v2 --fixtures`

| Field | Value |
| --- | --- |
| paper_only | true |
| live_execution | false |
| recommendation | **RESEARCH_MORE** |
| reason | required datasets missing; machinery is fail-closed |
| missing | `sqlite_db`, `liquidation_events` |
| combined N | 0 |
| combined OOS N | 0 |
| liquidation study | **N_INSUFFICIENT** |
| ablation | BLOCKED_ON_DATA |
| walk-forward | BLOCKED_ON_DATA |

JSON: `research/reports/v2.json`.

### `uv run -m src.cli.run_books --all`

| Book | N | PF | expectancy | max DD | win rate | avg R | net return | Sharpe | Sortino | Missing / message |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| BTC_LONG | **0** | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | `BTC_1h_candles` — insufficient BTC 1h candles: 0 |
| HYPE_LONG | **0** | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | `HYPE_5m_candles` — insufficient HYPE 5m candles: 0 |
| ALT_SHORT | **0** | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | `alt_universe_candles` — ALT_SHORT_XYZ stub: per-alt OI/funding/depth/liq missing |
| COMBINED | **0** | — | — | — | — | — | — | — | — | no fills; not a live portfolio |

JSON: `research/reports/books.json`.

Also absent (would be required before any non-zero ALT_SHORT or liq-flip study): `per_alt_open_interest`, `per_alt_funding`, `per_alt_liquidations`, L2/depth, BTC 5m.

### Legacy REJECTED_GENERIC backtest

```
uv run -m src.cli.run_backtest --config config/strategy.yaml
```

Exit 1 (cheap fail-closed):

```
Backtest failed: database file does not exist: /workspace/data/hype.db
```

Log: `research/reports/legacy_backtest.stdout.txt`.

No PF is claimed for this path in this checkout. Historical docs still cite generic range-sweep PF ~0.31 from a previous machine that had `data/hype.db`; that file is not here.

## 3. In-repo fixture gate histogram (not fills)

`--fixtures` runs the constitution battery through `evaluate_v2`. This is **gate correctness**, not a walk-forward PnL study. Eligible ≠ profitable.

| Rejection reason | Count |
| --- | --- |
| ELIGIBLE | 3 |
| NO_TRADE_WRONG_SYMBOL_CLASS | 5 |
| NO_TRADE_NO_LIQUIDATION_FLIP | 2 |
| NO_TRADE_DATA_STALE | 2 |
| NO_TRADE_REGIME | 1 |
| NO_TRADE_CONFIRMATION_1 | 1 |
| NO_TRADE_LOW_RR | 1 |
| NO_TRADE_INVALID_STOP | 1 |
| NO_TRADE_SL_WIDEN | 1 |
| NO_TRADE_MARTINGALE | 1 |
| NO_TRADE_REVENGE_SIZE | 1 |
| NO_TRADE_OUT_OF_ORDER | 1 |
| **Total cases** | **20** |

Eligible 3: BTC_LONG, HYPE_LONG, ALT_SHORT (complete synthetic snaps). Wrong symbol class 5: ETH long, ETH short, BTC short, HYPE short, alt long. Huge-liq-without-reclaim counts under `NO_TRADE_NO_LIQUIDATION_FLIP`. Stale liq and missing-liq-as-zero count under `NO_TRADE_DATA_STALE`.

## 4. Recommendation

**RESEARCH MORE.** Need a populated `data/hype.db` (candles + BTC 1h/4h + per-asset liq/OI/funding/L2) before F/G/H/I/J in the constitution can be filled with non-zero N. Live stays OFF.
