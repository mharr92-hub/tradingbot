# Next Alpha Phase Plan

## 1. Current phase

Alpha research and validation phase.

The foundation phase is complete enough to stop infrastructure work and shift to evidence production. Existing findings show:

- Real BTC/ETH regime is complete and improves quality versus the synthetic HYPE-only regime, but the available backtest remains unprofitable.
- HYPE OI storage is complete.
- HYPE funding storage and funding analytics are complete.
- Liquidation collector storage and collector plumbing are complete; cluster analysis should wait for enough retained events.
- Market-quality gate is complete and should remain a safety guardrail, not a new alpha project.
- Claude alpha research and HYPE alpha research both identify BTC/ETH regime, OI divergence, funding analytics, liquidation clusters, and buyback intensity as the next alpha candidates.
- Foundation data audit confirms the core datasets are ready for observation-only research.

## 2. Highest ROI project

OI divergence research.

| Field | Assessment |
| --- | --- |
| Expected impact | HIGH. Best PF-per-effort fakeout filter after regime foundation; directly tests whether breakouts are supported by new positioning or only short covering. |
| Implementation difficulty | LOW-MEDIUM. OI storage is complete; remaining work is point-in-time candle alignment, feature labeling, and validation. |
| Data availability | READY. HYPE OI rows are already persisted with timestamp, asset, source, and snapshot JSON. |
| Estimated time to evidence | 3-5 research days for first no-lookahead table; 1-2 weeks for confidence across regimes. |
| Recommended order | 1 |

## 3. Highest alpha project

Liquidation cluster research.

| Field | Assessment |
| --- | --- |
| Expected impact | VERY HIGH. Highest setup ceiling because clusters can create HYPE-native flush/reversion and crash-short contexts rather than only filtering existing entries. |
| Implementation difficulty | HIGH. The collector is complete, but the signal needs sufficient retained events, no-lookahead clustering, cascade labeling, and validation. |
| Data availability | PARTIAL. Schema and collector are ready; current readiness depends on accumulating live liquidation events. |
| Estimated time to evidence | 2-4 weeks after enough event history exists for cluster/cascade samples. |
| Recommended order | 5 for signal research; data collection should remain active in the background. |

## 4. Fastest project to validate

Funding acceleration research.

| Field | Assessment |
| --- | --- |
| Expected impact | MEDIUM. Best as exit/de-risk timing for crowded or parabolic longs, not as a standalone entry trigger. |
| Implementation difficulty | LOW. Funding acceleration is already implemented as a transform over stored funding samples. |
| Data availability | READY. HYPE funding rows and funding analytics are complete. |
| Estimated time to evidence | 1-3 research days for first labeled study. |
| Recommended order | 3 |

## 5. Recommended next 30 days

| Order | Project | Expected impact | Difficulty | Data availability | Estimated time to evidence |
| ---: | --- | --- | --- | --- | --- |
| 1 | OI divergence research | HIGH. Highest ROI filter for breakout quality and fakeout removal. | LOW-MEDIUM | READY. Persisted OI series exists. | 3-5 days initial evidence; 1-2 weeks stronger evidence. |
| 2 | Real BTC regime validation | HIGH. Validates survival filter quality and confirms whether regime gains persist beyond the first BTC/ETH backtest. | LOW | READY. BTC/ETH 1h and 4h candles are stored and consumed. | 3-5 days. |
| 3 | Funding acceleration research | MEDIUM. Exit/de-risk overlay for fast crowding changes. | LOW | READY. Funding analytics already expose acceleration. | 1-3 days. |
| 4 | Funding percentile research | MEDIUM. Crowding/capitulation context that pairs naturally with OI divergence. | LOW | READY. Funding percentile is already implemented. | 2-4 days. |
| 5 | Liquidation cluster research | VERY HIGH. Highest alpha ceiling and potential setup generator. | HIGH | PARTIAL. Collector/storage ready; needs retained live events. | 2-4 weeks after enough events. |
| 6 | Buyback intensity research | MEDIUM-HIGH strategically, MEDIUM intraday. Best as regime/context overlay rather than trigger. | HIGH | NOT READY. Requires protocol-fee/Assistance-Fund flow sourcing or a validated proxy. | 3-4 weeks for first useful proxy study. |

30-day execution:

- Days 1-5: Produce no-lookahead OI divergence evidence and rerun real BTC regime validation on the same evaluation harness.
- Days 6-10: Validate funding acceleration and funding percentile as overlays against the OI/regime-filtered sample.
- Days 11-20: Combine only the proven filters into candidate alpha stacks; compare PF, drawdown, trade count, and regime splits.
- Days 21-30: Begin liquidation cluster evidence once enough events exist; in parallel, scope buyback data sourcing and build only the smallest proxy needed for a first pass.

Recommended order: OI divergence, real BTC regime validation, funding acceleration, funding percentile, liquidation cluster, buyback intensity.
