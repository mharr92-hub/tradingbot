# BTC/ETH Regime Backtest Report

Generated from `data/hype.db` after running:

```powershell
uv run python scripts/seed_backfill.py --days 180
uv run -m src.cli.run_backtest --config config/strategy.yaml --configs A,B,C
```

## Backfill

Backfill command completed successfully.

Rows inserted by command:

| Dataset | Rows inserted |
|---|---:|
| HYPE 5m candles | 3878 |
| HYPE 15m candles | 4887 |
| HYPE 1h candles | 4291 |
| HYPE 4h candles | 1070 |
| HYPE funding | 500 |
| BTC/ETH candles | 10800 |

Final stored candle coverage:

| Asset | Timeframe | Count | Missing candles | Gap segments |
|---|---:|---:|---:|---:|
| HYPE | 5m | 5027 | 0 | 0 |
| HYPE | 15m | 5009 | 0 | 0 |
| HYPE | 1h | 4321 | 0 | 0 |
| HYPE | 4h | 1081 | 0 | 0 |
| BTC | 1h | 4320 | 0 | 0 |
| BTC | 4h | 1080 | 0 | 0 |
| ETH | 1h | 4320 | 0 | 0 |
| ETH | 4h | 1080 | 0 | 0 |

BTC/ETH 5m and 15m counts are zero by design. The real regime implementation only requires BTC/ETH 1h and 4h candles.

## Backtest Window

| Field | Value |
|---|---:|
| HYPE 5m candles | 5027 |
| Start ms | 1778777400000 |
| End ms | 1780285200000 |

## Before/After

The old synthetic regime was recreated without reverting code by using the previous HYPE 4h close vs HYPE 4h EMA20 proxy for both BTC and ETH. The new run used stored BTC/ETH 1h and 4h candles.

| Metric | Synthetic HYPE-only regime | Real BTC/ETH regime |
|---|---:|---:|
| Trades | 157 | 161 |
| Long trades | 145 | 145 |
| Short trades | 12 | 16 |
| Win rate | 59.24% | 57.76% |
| Profit factor | 0.2937 | 0.3162 |
| Average win | 13.8009 | 12.0248 |
| Average loss | -68.2709 | -52.0115 |
| Expectancy | -19.6551 | -15.0216 |
| Max drawdown | 31.00% | 24.34% |
| Net return | -30.86% | -24.18% |

Trade regime distribution:

| Regime | Synthetic trades | Real BTC/ETH trades |
|---|---:|---:|
| BEAR | 12 | 16 |
| BULL | 37 | 117 |
| STRONG_BULL | 108 | 28 |

Regime bar distribution:

| Regime | Synthetic bars | Real BTC/ETH bars |
|---|---:|---:|
| BEAR | 833 | 1127 |
| BULL | 3088 | 2818 |
| CHOP | 775 | 984 |
| STRONG_BULL | 331 | 98 |

BTC/ETH filter effect:

| Measure | Count |
|---|---:|
| Trades/signals rejected by BTC/ETH path | 0 |
| Long entries saved from BTC/ETH BEAR/RISK_OFF | 0 |

The BTC/ETH regime did not directly remove entry bars in this sample. The improvement came from more realistic regime classification and trade management context: fewer STRONG_BULL classifications, more BEAR/CHOP bars, lower average loss, lower drawdown, and better profit factor.

## Conclusion

Real BTC/ETH regime quality improved versus the recreated synthetic baseline in this window:

| Quality check | Result |
|---|---|
| Profit factor improved | PASS |
| Max drawdown improved | PASS |
| Expectancy improved | PASS |
| Net return improved | PASS |
| Strategy profitable | FAIL |

Verdict: YES, BTC/ETH regime improved quality, but the strategy remains unprofitable over this available HYPE 5m window. Do not tune from this result alone.

## Validation

```powershell
uv run python -m compileall src tests scripts
uv run pytest tests/ -v
```

Results:

| Command | Result |
|---|---|
| compileall | PASS |
| pytest | PASS, 173 passed |

