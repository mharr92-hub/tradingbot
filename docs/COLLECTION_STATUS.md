# Collection Status

Scope: database audit only. No code, strategy, signal, risk, trading, or collector behavior was changed.

Generated: `2026-06-15T01:02:17.835402Z`

Window checked: `2026-06-15T00:02:17.835402Z` to `2026-06-15T01:02:17.835402Z`

## Counts

| Dataset | Count 1h ago | Count now | Rows added last hour |
| --- | ---: | ---: | ---: |
| Liquidation events | 0 | 0 | 0 |
| HYPE open interest | 128,209 | 128,209 | 0 |
| HYPE funding | 128,709 | 128,709 | 0 |

## Latest Timestamps

| Dataset | Latest timestamp |
| --- | --- |
| Liquidation events | n/a |
| HYPE open interest | 2026-06-02T10:29:17.272000Z |
| HYPE funding | 2026-06-02T10:29:17.272000Z |
| HYPE 5m candles | 2026-06-02T10:20:00Z |

## Status

| Check | Answer |
| --- | --- |
| Are rows actively increasing? | NO |
| Is any collector stale? | YES |
| Collectors healthy? | NO |

## Read

The alpha lab is not currently receiving fresh database rows. Liquidation events remain at `0`, and OI/funding/candle timestamps are stale versus the audit window.
