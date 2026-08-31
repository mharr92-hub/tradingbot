# Corrected Confidence Analysis

No thresholds, strategy logic, risk settings, live trading, or order placement were changed for this analysis.

## 1. Runtime Summary
- Duration: 21600 seconds, 6h 00m 00s configured paper run.
- Evaluations: 72
- Valid signals: 5
- Planned trades: 5
- Reconnects: 0
- Errors: 0
- Orders placed: 0
- Regime distribution: {"BULL": 64, "STRONG_BULL": 8}

## 2. Candidate Confidence Analysis
- Average candidate confidence: 42.24
- Median candidate confidence: 41.66
- Min candidate confidence: 0.00
- Max candidate confidence: 100.00
- Candidate confidence by side: {"long": {"average": 84.48763888888888, "count": 72, "max": 100.0, "median": 83.33, "min": 83.33}, "short": {"average": 0.0, "count": 72, "max": 0.0, "median": 0.0, "min": 0.0}}
- Candidate confidence by regime: {"BULL": {"average": 41.665, "count": 128, "max": 83.33, "median": 41.665, "min": 0.0}, "STRONG_BULL": {"average": 46.874375, "count": 16, "max": 100.0, "median": 41.665, "min": 0.0}}

Interpretation: longs had consistently high candidate confidence because the market window was BULL/STRONG_BULL. Shorts had zero candidate confidence because the regime correctly disallowed shorts throughout the sample.

## 3. Final Confidence Analysis
- Average final confidence: 3.47
- Confidence of planned trades: [100.0, 100.0, 100.0, 100.0, 100.0]
- Confidence of accepted signals: [100.0, 100.0, 100.0, 100.0, 100.0]

Final confidence remains low on average because it is zero for rejected side decisions. That is expected and now separated from candidate quality.

## 4. Near-Miss Analysis
- Candidate confidence 40-49: 0
- Candidate confidence 45-49: 0
- Candidate confidence 48-49: 0
- Candidate confidence 49+: 67

The 49+ bucket is high because 67 rejected long candidates scored 83.33 but failed the final squeeze-release entry trigger. These are high-quality context candidates, not accepted entries.

## 5. Top Rejection Reasons
- regime restrictions: count 72, percentage 51.8%, average candidate confidence 0.00
- entry trigger / structure timing: count 67, percentage 48.2%, average candidate confidence 83.33
- 15m confirmation: count 0, percentage 0.0%, average candidate confidence N/A
- volume confirmation: count 0, percentage 0.0%, average candidate confidence N/A
- trend alignment: count 0, percentage 0.0%, average candidate confidence N/A
- structure: count 0, percentage 0.0%, average candidate confidence N/A
- anti-parabolic: count 0, percentage 0.0%, average candidate confidence N/A
- funding: count 0, percentage 0.0%, average candidate confidence N/A
- OI: count 0, percentage 0.0%, average candidate confidence N/A
- risk filters: count 0, percentage 0.0%, average candidate confidence N/A
- other: count 0, percentage 0.0%, average candidate confidence N/A

Raw reasons:
- short:regime_not_short_allowed: 72
- long:squeeze_release_up_required: 67

## 6. Long Engine Assessment
Assessment: reasonable, but entry-trigger selective.

Longs produced 5 valid/planned signals, all with final confidence 100.00. The long side is no longer proven globally too strict, but the 67 high-candidate rejections show that the squeeze-release entry trigger is the main source of selectivity in this bullish sample.

## 7. Short Engine Assessment
Assessment: reasonable for this bullish sample.

Shorts were rejected by regime restrictions in every evaluation. Because the run contained only BULL and STRONG_BULL regimes, this is expected safety behavior rather than evidence that short logic is too strict.

## 8. Is The Bot Genuinely TOO STRICT?
Classification: REASONABLE / SELECTIVE.

The corrected run produced 5 valid/planned long signals in 6 hours with zero orders placed and zero errors. It is not globally no-trade anymore. However, 67 high-candidate rejected longs were blocked by the squeeze-release requirement, so the long side remains selective around entry timing.

The prior TOO STRICT conclusion is weakened by corrected telemetry. The bot planned 5 trades in this 6-hour sample. The stronger conclusion is that market context was bullish and the strategy is selective around final long entry timing.

## 9. Single Best Tuning Candidate
Candidate: `indicators.squeeze_min_bars`.

Reason: the dominant actionable long-side blocker was `long:squeeze_release_up_required`. The closest explicit config parameter controlling this family of behavior is `indicators.squeeze_min_bars`. Do not modify it yet; test it only in paper/backtest comparison.

## 10. Launch Readiness
Choice: 7-day paper.

Do not move to $100 live telemetry mode yet. The corrected telemetry now works and the run was stable, but this was one bullish 6-hour sample. A 7-day paper run is needed to cover CHOP, BEAR, and transition regimes before live risk is justified.

## Next Step
Run a 7-day paper comparison with corrected candidate/final confidence telemetry before considering $100 live telemetry mode.
