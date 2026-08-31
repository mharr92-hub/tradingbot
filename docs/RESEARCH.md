# Research books (V2 constitution)

Paper / Python backtest candidates. Not live trading. Books are **OFF** unless you pass `--book` / `--all`.

V2 does **not** discard the three books. Default stack `htf_1h_exec_15m`: 4h regime filter, 1h trend, 15m the trade (C1+C2 collapsed), 5m optional. Sibling `v2_5m` keeps the original 4h/1h/15m/5m machine. Liquidation **flip**, RR>3, structural SL, data quality, and direction policy stay mandatory.

## How to run

```bash
# V2 constitution report (liq study / ablation / old vs V2; fail-closed if data missing)
uv run -m src.cli.run_v2
make v2

# Each book separately (Python source of truth; V2 gates applied)
uv run -m src.cli.run_books --book BTC_LONG
uv run -m src.cli.run_books --book HYPE_LONG
uv run -m src.cli.run_books --book ALT_SHORT
uv run -m src.cli.run_books --all

# Historical HYPE vol-breakout path (REJECTED_GENERIC, not the research default)
uv run -m src.cli.run_backtest --config config/strategy.yaml
make legacy-backtest
```

Fail-closed: missing spread / slippage / funding / liquidation / OI / L2 → no fill. `--inject-quality` is fixture/debug only. Missing liq is **not** treated as zero.

## State machines

Default (`htf_1h_exec_15m`) BTC/HYPE LONG: `WAIT_HTF_BULL → WAIT_LONG_LIQUIDATION → WAIT_ABSORPTION_RECLAIM → WAIT_15M_CONFIRMATION → VALIDATE_RISK_RR → PLACE_ENTRY_LADDER → MANAGE_POSITION → CLOSED`

Default ALT SHORT: `WAIT_HTF_BEAR → WAIT_SHORT_SQUEEZE → WAIT_SHORT_LIQUIDATIONS → WAIT_EXHAUSTION_REJECTION → WAIT_15M_CONFIRMATION → VALIDATE_RISK_RR → PLACE_ENTRY_LADDER → MANAGE_POSITION → CLOSED`

Sibling `v2_5m` inserts `WAIT_5M_TRIGGER` after 15m (5m is a mandatory gate there). Missing 5m must not block the default stack.

Out-of-order or stale liquidation/confirm/trigger/pending → RESET. Liquidation magnitude alone never reaches `PLACE_ENTRY_LADDER`.

## Book A — BTC_LONG

Hypothesis: 4h BTC regime filter **and** 1h bullish; then long-liq flush near support → absorption/reclaim → 15m structure **is** the trade. Squeeze/rvol = optional 5m timing only.

- Direction: long only. Flat in CHOP/DOWN/UNKNOWN (permission matrix) and when V2 AND fails.
- Benchmark: BTC buy-and-hold, unconditional drift, random entries, MA/trend hold, after costs.
- Falsification: cannot beat buy-and-hold + random after costs on OOS with reported N; or depends on squeeze or liq magnitude as the alpha source.
- Ablation (required): `htf_1h_exec_15m` **with** flip vs **without** flip. Without-flip is generic 1h+15m trend; expected to lose vs drift. Not a live book.

## Book B — HYPE_LONG

Same long stack, **hard-gated by real BTC regime** (not HYPE 4h reused as BTC).

- Liquidation **flip** is a mandatory confirmation, not an entry recipe.
- Buyback is not an entry trigger.
- Benchmark: HYPE buy-and-hold / drift / random + costs. Capturing bull drift is not alpha.

## Book C — ALT_SHORT_XYZ

Universe: Hyperliquid cryptos **except** BTC, HYPE, ETH. Short only.

X_SIGNAL crowding (OI/funding + RS/BTC_DOWN + failed 1h + quality) is still required as a **component**. V2 **supersedes** crowding-only: add 1h bear, squeeze/exhaustion, **short-liq flip**, 15m trade, structural SL, net basket R>3. Sibling `v2_5m` still requires 5m C2.

Illiquid names fail closed (min volume/OI/depth/spread/slippage).

Explosive BTC bull vs ALT_SHORT is a **test** (`explosive_btc_bull_mode: report` in `config/v2.yaml`). Do not assume disable.

### Permission matrix (not an optimizer)

| BTC regime | BTC_LONG | HYPE_LONG | ALT_SHORT |
| --- | --- | --- | --- |
| UP | allow | allow | idiosyncratic XYZ + flip only |
| CHOP / UNKNOWN | flat | flat | flat |
| DOWN | flat | flat | systemic XYZ + flip; must beat **cash** |

BTC+HYPE longs are correlated. N alt shorts are not N independent bets (`src/v2/portfolio.py`). Existing risk caps are not raised.

### Data missing for alt-short / liq flip

SQLite is HYPE-centric (plus BTC/ETH 1h/4h). Typically **absent**: per-alt OI, funding, L2, liquidation history, alt 5m, BTC 5m.

When missing, gates return **N=0** and log fields. That is **not** a passing result. Default recommendation: **RESEARCH MORE**.

## Ladder / TP / SL

- 3 preplanned entries (default 40/35/25; also 50/30/20 and 33/33/34). No martingale, no add-to-loser, no revenge/streak/confidence sizing, no FOMO chase.
- Worst-case E1+E2+E3+costs ≤ max trade risk (existing cap, not raised).
- 3 TPs mapped to structure/liquidity. Do not invent a fantasy TP3 to hit 3R.
- NET basket R = Σ(weight_i * R_i) − costs > 3.0. Recalc WAE after fills.
- SL is structural invalidation, exists before E1, **never widened**. BE-after-TP1 default OFF.

## Process quality vs PnL

A rule-perfect −1R is GOOD. A rule-breaking +5R is BAD. Track both (`src/v2/research.py`).

## Recommendation classes

`REJECT` / `RESEARCH MORE` / `PAPER-READY` / `SMALL-LIVE-READY`

Never `SMALL-LIVE-READY` because in-sample PF > 1.5. Live stays OFF in this PR.

## Dual backtest contract

See `research/tradingview/README.md`. Pine vs Python PF is valid only for the **price/volume** `htf_1h_exec_15m` stack (`BTC_Long_1h15m` / `HYPE_Long_1h15m`). Liq/OI/funding/L2/X_SIGNAL/flip is Python-only.
