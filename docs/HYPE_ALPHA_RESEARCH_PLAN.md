# HYPE Alpha Research Plan

> Research roadmap for seven candidate alpha signals on HYPE (Hyperliquid).
> Scope: **edge discovery only** — no implementation, no architecture. PF / frequency
> figures are **hypotheses to be measured**, not promises. The strategy goal this plan
> serves: **PF > 1.5, scalable leverage, 3–12 trades/day**, long-biased scalp/intraday.

---

## Scoring key

- **Implementation difficulty** — research+data effort to get a *usable, point-in-time, no-lookahead* series. Not code quality.
- **Expected impact** — contribution to the strategy goal (PF, survival, leverage-scalability), not raw predictive R².
- **Estimated PF impact** — directional hypothesis vs the current generic squeeze/trend baseline. Ranges are priors to validate.
- **Estimated frequency impact** — does the signal **add** setups (generator), **remove** setups (filter), or leave count roughly **neutral** (timing/exit/context).

A signal that *removes* trades can still be HIGH impact: cutting the worst losers is the cheapest PF.

---

## Signal-by-signal

### 1. Buyback intensity
- **Thesis:** Assistance Fund buys HYPE funded by protocol fees → a price-insensitive bid that scales with platform volume. Longs on high-buyback days have a co-buyer; the structural floor is conditional, not constant.
- **Data source:** Protocol fee revenue / Assistance Fund on-chain buy flow (explorer / chain queries / fee endpoints). Proxy: platform volume → fee estimate.
- **Availability today:** ❌ Not collected. Requires a new external/on-chain data acquisition pipeline.
- **Data already exists in-system?** No.
- **Implementation difficulty:** **HIGH** — sourcing + validating fee→buyback estimation, daily cadence, attribution to AF wallets.
- **Expected impact:** Strategic conviction HIGH, but as a *tradeable intraday signal* it is slow (daily) and overlaps with the BTC-regime filter. It is a **context/regime overlay**, not a trigger.
- **Estimated PF impact:** +0.10 to +0.20 (by conditioning long aggressiveness to high-bid regimes; partially redundant with BTC regime).
- **Estimated frequency impact:** Reduces frequency in low-volume/low-buyback decay (correctly stands the bot down).

### 2. Funding percentile
- **Thesis:** Funding extremes = leverage crowding. High positive percentile = crowded longs / squeeze fuel; deep-negative percentile during flushes = capitulation → high-probability long into the buyback.
- **Data source:** Hyperliquid hourly funding (live `activeAssetCtx`; history via funding REST). Percentile = rank of current funding in a rolling trailing window.
- **Availability today:** ✅ Live funding + historical funding are reachable. Needs a stored rolling window to compute percentiles.
- **Data already exists in-system?** Yes (funding stream + history). Percentile series must be derived/stored.
- **Implementation difficulty:** **LOW** — pure transform over an existing series.
- **Expected impact:** MEDIUM — strong as a *context filter* and capitulation-long trigger; weaker standalone.
- **Estimated PF impact:** +0.10 to +0.20.
- **Estimated frequency impact:** Slightly reduces (filters crowded-long entries); enables a *new* capitulation-long context.

### 3. Funding acceleration
- **Thesis:** The 2nd derivative of funding flags crowding building or exhausting faster than level alone. Vertical funding into record OI = distribution/blow-off → de-risk / exit signal.
- **Data source:** Same funding series as #2 (rate of change of rate). Hourly cadence gives ~8× the resolution of 8h venues.
- **Availability today:** ✅ Derived from the same funding data.
- **Data already exists in-system?** Yes (same source as #2).
- **Implementation difficulty:** **LOW** — derivative of an existing series; main work is smoothing/denoising.
- **Expected impact:** MEDIUM — most valuable for **exit/de-risk timing** on parabolic longs, less for entries.
- **Estimated PF impact:** +0.05 to +0.15 (mostly via better exits / avoiding blow-off tops).
- **Estimated frequency impact:** Neutral (timing/exit overlay).

### 4. OI expansion / divergence
- **Thesis:** Price↑ + OI↑ = real, new-money move (continuation). Price↑ + OI↓ = short-covering = fade. The cleanest fakeout filter HYPE offers.
- **Data source:** Open interest from `metaAndAssetCtxs` (live + pollable). OI delta = change vs trailing bars, sign-compared to price delta.
- **Availability today:** ✅ OI is reachable live and via REST. Needs a stored OI time series to compute deltas/divergence.
- **Data already exists in-system?** Yes (OI fetchable; an OI history table/series must be persisted).
- **Implementation difficulty:** **LOW–MEDIUM** — straightforward once OI is stored with candle alignment.
- **Expected impact:** **HIGH** — directly removes the worst low-quality breakout fires; best PF-per-unit-effort.
- **Estimated PF impact:** +0.15 to +0.35.
- **Estimated frequency impact:** Reduces by ~10–25% (a filter), concentrating on higher-quality fires.

### 5. Liquidation cluster
- **Thesis:** Visible liquidation map → magnet levels (clusters pull price) and cascade detection (momentum→reversion). A long-liquidation cascade flushing into the buyback bid is HYPE's best reward-to-risk setup; also the only sound basis for a crash-short.
- **Data source:** Hyperliquid liquidation events (on-chain / liquidation feed). Not part of the current trade/book/funding stream.
- **Availability today:** ❌ Not collected. No liquidation channel/source wired; requires new acquisition.
- **Data already exists in-system?** No.
- **Implementation difficulty:** **HIGH** — sourcing liquidation events, building a clustering/heatmap model and a cascade detector with no lookahead.
- **Expected impact:** **HIGH** — generates new, high-RR mean-reversion setups; stops located at liquidation extremes → improves leverage-scalability.
- **Estimated PF impact:** +0.20 to +0.50 on the setups it creates (highest ceiling of any signal here).
- **Estimated frequency impact:** **Adds** setups (+1–4/day plausibly), and supplies the crash-short trigger.

### 6. Order-book imbalance
- **Thesis:** Top-N bid/ask depth ratio and resting-wall behavior time entries and reduce slippage on a thin book. Better *location*, not better *prediction*.
- **Data source:** L2 book (`l2Book`). Depth/imbalance components are already computed for the market-quality layer.
- **Availability today:** ✅ Live; depth fields already derived in the market-quality path.
- **Data already exists in-system?** Yes (already flowing and partially computed).
- **Implementation difficulty:** **LOW** — data is present; work is defining the imbalance feature and validating predictiveness at 5m.
- **Expected impact:** **LOW** standalone — noisy at 5m; best as an **execution-timing** enhancer on top of a primary signal.
- **Estimated PF impact:** +0.05 to +0.15 (mostly via fills/slippage, i.e. realized PF, not signal accuracy).
- **Estimated frequency impact:** Neutral (entry-timing overlay).

### 7. Real BTC/ETH regime
- **Thesis:** HYPE is high-beta in risk-off; a regime view blind to actual BTC walks longs into systemic bleeds. Real BTC/ETH trend + dominance gates the entire book (long-only vs allow-short vs flat) and removes the largest losers.
- **Data source:** External public BTC/ETH candles (e.g. a public spot/perp REST). Independent of Hyperliquid; trivially available, currently not wired.
- **Availability today:** ⚠️ Freely available **externally**, **not collected** today (cross-asset backfill is unimplemented).
- **Data already exists in-system?** No (must be acquired; acquisition is easy and free).
- **Implementation difficulty:** **LOW–MEDIUM** — data is easy; the work is the regime definition and no-lookahead alignment to HYPE bars.
- **Expected impact:** **HIGH** — survival filter; prevents the single biggest loss cluster (longs in BTC-led risk-off). Highest *risk-adjusted* value in the list.
- **Estimated PF impact:** +0.20 to +0.40 (concentrated in tail avoidance / drawdown reduction).
- **Estimated frequency impact:** Reduces by ~10–30% (gates longs off in risk-off regimes).

---

## Ranking

### HIGH IMPACT
| Signal | Why | Difficulty | Data exists? |
|---|---|---|---|
| **Real BTC/ETH regime** | Removes the largest loss cluster; gates the whole book; data is free | LOW–MED | No (easy to acquire) |
| **OI expansion / divergence** | Best PF-per-effort fakeout filter; data already reachable | LOW–MED | Yes (needs storage) |
| **Liquidation cluster** | Highest RR ceiling; generates HYPE-native setups + crash-short trigger | HIGH | No (must acquire) |

### MEDIUM IMPACT
| Signal | Why | Difficulty | Data exists? |
|---|---|---|---|
| **Funding percentile** | Crowding context + capitulation-long trigger | LOW | Yes |
| **Funding acceleration** | Exhaustion/exit timing on parabolic longs | LOW | Yes |
| **Buyback intensity** | High strategic conviction but slow + hard data + overlaps BTC regime | HIGH | No |

### LOW IMPACT
| Signal | Why | Difficulty | Data exists? |
|---|---|---|---|
| **Order-book imbalance** | Execution-timing/slippage only; noisy at 5m | LOW | Yes (already flowing) |

---

## Returns

### 1. Existing data already available
- **Funding** (live `activeAssetCtx` + historical funding) → enables **funding percentile** and **funding acceleration** with only derived/stored transforms.
- **Open interest** (live + pollable via `metaAndAssetCtxs`) → enables **OI expansion/divergence** once an OI time series is persisted alongside candles.
- **L2 order book** (live `l2Book`; depth/imbalance components already computed for the market-quality gate) → enables **order-book imbalance** at near-zero acquisition cost.

### 2. Missing data
- **Liquidation events** — no feed/source wired; required for the liquidation-cluster signal (and the only sound crash-short trigger). Highest-value missing dataset.
- **Buyback / protocol-fee / Assistance-Fund flow** — not collected; required for buyback intensity.
- **BTC/ETH (and dominance/risk proxy)** — not collected in-system; freely available externally. *Cheapest gap to close of the three.*

### 3. Highest-impact next alpha project
**Real BTC/ETH regime.** It is HIGH impact (eliminates the largest, most dangerous loss cluster — longs into BTC-led risk-off), the data is **free and trivial to acquire**, and it is a prerequisite that makes every other long signal safer. It also unblocks correct gating of the crash-short. Best impact-to-effort ratio in the entire plan.

Runner-up (and the highest *upside* project): **liquidation cluster** — but it is gated by a non-trivial data-acquisition effort, so it should be sequenced after the cheap wins and after the liquidation dataset is being collected (see §4 and the 30-day data-collection program).

### 4. Recommended order of implementation
1. **Real BTC/ETH regime** — HIGH impact, easy data, prerequisite filter. Do first.
2. **OI expansion / divergence** — HIGH impact, data reachable; biggest PF-per-effort. Do second.
3. **Funding percentile** — LOW effort, MEDIUM impact; reuses existing funding data; pairs naturally with OI.
4. **Funding acceleration** — LOW effort; extends #3; mainly improves exits/de-risk.
5. **Liquidation cluster** — begin **data collection immediately in parallel** (it has the longest lead time and highest ceiling); implement the signal once a clean, lookahead-free liquidation series and cluster model exist.
6. **Buyback intensity** — start fee/AF-flow collection in parallel with #5; implement as a regime overlay after BTC regime (#1) is in, to avoid double-counting.
7. **Order-book imbalance** — last; layer on as an entry-timing/slippage enhancer once primary signals are validated.

**Sequencing logic:** ship the cheap, high-impact *filters* first (1–4) to lift PF and cut tail losses with minimal data work, while the two expensive *generators* with the longest data lead times (liquidation, buyback) collect in the background. Execution-timing polish (7) comes only after the alpha is proven.

> **Cross-reference:** the 30-day data-collection program (book snapshots, CVD, liquidations, OI, funding, fees/buyback, basis, BTC/ETH context) defined in the strategy audit is the input that unblocks projects #5 and #6 — start it now regardless of implementation order.
