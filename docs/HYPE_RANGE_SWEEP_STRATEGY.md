# HYPE Range Sweep Strategy

Scope: research only. No live trading, order placement, strategy tuning, risk sizing, or existing behavior changes.

## Rules

- Detect a range from HYPE 5m candles with at least two rejected touches near the high and low.
- Require the range width to be at least 2x ATR stop distance.
- Require enough closes inside the range and volume or OI build inside the range.
- Long: price sweeps below range low, closes back inside, prints a rejection wick, and BTC is not bearish.
- Short: price sweeps above range high, closes back inside, prints a rejection wick, and BTC is bearish.
- Entry is the reclaim candle close. TP1 is range midpoint, TP2 is the opposite side, and stop is outside the sweep wick.
- Candidate trades split risk evenly: half exits at TP1 and half at TP2 or stop.

## Sample

- Asset: `HYPE`
- Window start: `2026-05-14T16:50:00+00:00`
- Window end: `2026-06-02T10:25:00+00:00`
- Ranges detected: `29`
- Candidate trades: `8`
- Ranges CSV: `data/research/range_sweep_ranges.csv`
- Trades CSV: `data/research/range_sweep_trades.csv`

## Results

| Side | Trades | Win rate | PF | Avg R | Max DD R |
| --- | ---: | ---: | ---: | ---: | ---: |
| long | 1 | 0.0% | 0.00 | -1.00 | -1.00 |
| short | 7 | 14.3% | 0.36 | -0.52 | -3.64 |
| total | 8 | 12.5% | 0.31 | -0.58 | -4.64 |

## Recent Ranges

| ID | End UTC | Low | Mid | High | Width | Touches | Inside |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 20 | 2026-05-27T06:15:00+00:00 | 59.176 | 60.5535 | 61.931 | 2.755 | 6/4 | 100.0% |
| 21 | 2026-05-27T14:35:00+00:00 | 59.677 | 61.4975 | 63.318 | 3.641 | 6/3 | 100.0% |
| 22 | 2026-05-28T03:55:00+00:00 | 57.0 | 58.732 | 60.464 | 3.464 | 2/6 | 100.0% |
| 23 | 2026-05-28T14:25:00+00:00 | 56.25 | 57.52 | 58.79 | 2.54 | 8/2 | 100.0% |
| 24 | 2026-05-28T23:05:00+00:00 | 57.309 | 59.7215 | 62.134 | 4.825 | 8/4 | 100.0% |
| 25 | 2026-05-29T17:35:00+00:00 | 61.4 | 64.408 | 67.416 | 6.016 | 7/8 | 100.0% |
| 26 | 2026-05-30T07:30:00+00:00 | 64.0 | 65.1515 | 66.303 | 2.303 | 7/2 | 100.0% |
| 27 | 2026-05-30T15:50:00+00:00 | 65.784 | 67.212 | 68.64 | 2.856 | 9/2 | 100.0% |
| 28 | 2026-05-31T01:45:00+00:00 | 67.011 | 68.2805 | 69.55 | 2.539 | 5/6 | 100.0% |
| 29 | 2026-05-31T18:10:00+00:00 | 67.468 | 68.409 | 69.35 | 1.882 | 6/5 | 100.0% |

## Candidate Trades

| Range | Side | Entry UTC | Entry | Stop | TP1 | TP2 | Exit | R | BTC |
| ---: | --- | --- | ---: | ---: | ---: | ---: | --- | ---: | --- |
| 4 | short | 2026-05-17T07:55:00+00:00 | 42.781 | 42.89659892693633399759082079 | 42.108 | 41.333 | stop | -1.00 | BEAR |
| 5 | short | 2026-05-17T15:00:00+00:00 | 43.423 | 43.54508517634386762296803861 | 42.958 | 42.441 | stop | -1.00 | BEAR |
| 9 | short | 2026-05-19T13:45:00+00:00 | 48.22 | 48.47463401136610683746933682 | 47.8075 | 47.183 | stop | -1.00 | BEAR |
| 16 | short | 2026-05-24T19:05:00+00:00 | 63.663 | 64.53928511605379784799843438 | 62.281 | 60.222 | end_of_horizon | 2.05 | BEAR |
| 18 | long | 2026-05-26T00:20:00+00:00 | 61.085 | 60.89040368915089223408493395 | 61.6955 | 62.429 | stop | -1.00 | MIXED |
| 20 | short | 2026-05-27T06:40:00+00:00 | 61.905 | 62.22617257285728866716093914 | 60.5535 | 59.176 | accepted_outside_range | -0.69 | BEAR |
| 23 | short | 2026-05-28T16:35:00+00:00 | 58.759 | 58.89696299275138514414056707 | 57.52 | 56.25 | stop | -1.00 | BEAR |
| 29 | short | 2026-05-31T20:25:00+00:00 | 69.284 | 69.37922494349923636106433675 | 68.409 | 67.468 | stop | -1.00 | BEAR |

## Promotion Verdict

Worth promoting to paper strategy: **NO**

NO: fewer than 20 candidate trades were generated; sample is too thin for paper promotion.
