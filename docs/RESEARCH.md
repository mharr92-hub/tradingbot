# Research books

Paper / Python backtest candidates. Not live trading. Books are **OFF** unless you pass `--book` / `--all`.

## How to run

```bash
# Each book separately (source of truth)
uv run -m src.cli.run_books --book BTC_LONG
uv run -m src.cli.run_books --book HYPE_LONG
uv run -m src.cli.run_books --book ALT_SHORT

# Combined paper report (still not a live portfolio)
uv run -m src.cli.run_books --all

# Historical HYPE vol-breakout path (REJECTED_GENERIC, not the research default)
uv run -m src.cli.run_backtest --config config/strategy.yaml
```

Fail-closed: if spread / slippage / funding are missing on a bar, that bar does not fill. `--inject-quality` is fixture/debug only.

## Book A — BTC_LONG

Hypothesis: 4h/1h trend continuation (EMA + market structure) gated by **BTC's own** 4h/1h regime UP. 5m/15m squeeze + relative volume = **trigger only**.

- Direction: long only. Flat in CHOP/DOWN/UNKNOWN.
- Benchmark: BTC buy-and-hold, unconditional drift, random entries, MA/trend hold, after costs.
- Falsification: cannot beat buy-and-hold + random after costs on OOS with reported N; or depends on squeeze as the alpha source.

## Book B — HYPE_LONG

Hypothesis: same long stack as BTC, **hard-gated by real BTC regime** (not HYPE 4h reused as BTC).

- Direction: long only. Flat when BTC regime is not UP. Never short HYPE.
- Liquidation clusters: collection/research only. Not an entry trigger.
- Buyback: not an entry trigger. Optional sizing stub only if `buyback_strength` is present.
- Benchmark: HYPE buy-and-hold / unconditional drift + random + costs. A long that only captures bull drift is **not** alpha.
- Falsification: OOS does not beat buy-and-hold after costs, or edge disappears when BTC_UP gate is removed (i.e. it was just drift).

## Book C — ALT_SHORT (`X_SIGNAL` v0)

Universe: Hyperliquid cryptos **except** BTC, HYPE, ETH. Short only.

`X_SIGNAL` is AND of existing indicators (no new RSI-style features):

1. BTC regime DOWN (systemic) **OR** alt bottom-decile relative strength vs BTC (idiosyncratic)
2. Crowding: OI elevated or rising (**not** the rejected standalone OI-divergence long mean-reversion recipe)
3. Funding percentile high / positive (crowding input, not standalone alpha)
4. Failed 1h structure (market structure + relative volume climax if available)
5. Market-quality gate PASS (fail-closed if spread/slippage/funding missing)

Without the AND → no trade.

### Permission matrix (not an optimizer)

| BTC regime | BTC_LONG | HYPE_LONG | ALT_SHORT |
| --- | --- | --- | --- |
| UP | allow | allow | idiosyncratic X_SIGNAL only |
| CHOP / UNKNOWN | flat | flat | flat |
| DOWN | flat | flat | systemic X_SIGNAL only; must beat **cash** |

### Data missing for alt-short

The current SQLite store is HYPE-centric (plus BTC/ETH 1h/4h for regime). Per-alt OI, funding, and L2 depth are typically **absent**. When they are missing, X_SIGNAL is a **gated stub**: it returns **no trades** and logs which fields are missing. It does not fake signals.

Benchmark for shorts: **CASH** (losing less than longs is not alpha) + random shorts + costs.

Falsification: N=0 because data is missing is **not** a passing result. If data exists and OOS does not beat cash after costs, reject the book.

## Dual backtest contract

See `research/tradingview/README.md`. Pine vs Python PF is valid only for price/volume ideas. This stack (OI/funding/liq/L2/X_SIGNAL) is Python-only.
