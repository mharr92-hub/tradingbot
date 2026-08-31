# Confidence Telemetry Audit

Scope:
- `src/cli/run_paper.py`
- `src/signals/filters.py`
- `src/signals/long_signal.py`
- `src/signals/short_signal.py`
- `src/data/store.py`
- SQLite `journal.snapshot_json`
- confidence summary/report helpers in `src/cli/run_paper.py`
- latest clean confidence run: SQLite journal rows 137-208, completion row 209

No strategy, threshold, risk, live trading, or order behavior was changed.

## Executive Result

Confidence telemetry persistence is mechanically healthy, but the confidence analytics pipeline is not healthy for near-miss analysis.

The exact `0.00` average is explained by signal-model semantics, not by SQLite corruption or report loading failure. In the clean run there were 72 signal evaluations, 144 side-level decisions, 0 valid signals, 0 planned trades, 0 missing confidence fields, and 0 non-zero confidence scores. Both signal models intentionally set `confidence_score=0.0` for blocked decisions, so averaging only final decision confidence across an all-rejected run must produce `0.00`.

## 1. Where Confidence Scores Are Generated

Confidence starts in the signal models:

- `src/signals/filters.py`: `SignalDecision.confidence_score` is the shared model field.
- `src/signals/long_signal.py`: valid long signals use `_confidence(passed)`, which returns `min(100.0, 50.0 + len(passed) * 7.5)`.
- `src/signals/short_signal.py`: valid short signals use `min(100.0, 55.0 + len(passed) * 6.5)`.
- `src/signals/long_signal.py` and `src/signals/short_signal.py`: blocked decisions return `confidence_score=0.0` from `_blocked(...)`.

Current confidence is final/accepted-signal confidence. It is not candidate quality confidence.

## 2. Where Confidence Scores Are Persisted

Paper telemetry is assembled in `src/cli/run_paper.py`:

- `_evaluate_latest_candle(...)` calls `LongSignal(cfg).check(...)` and `ShortSignal(cfg).check(...)`.
- `build_signal_evaluation_payload(...)` copies each side's `SignalDecision.confidence_score` into the paper payload.
- `_journal_decision(..., reason="signal_evaluated", payload=...)` serializes the payload with `json.dumps(...)`.
- `Store.insert_journal(...)` persists it through `src/data/store.py`.
- SQLite stores the JSON in `journal.snapshot_json`.

Persisted fields include:

- top-level `confidence_score`
- `confidence_by_side.long`
- `confidence_by_side.short`
- `long_confidence_score`
- `short_confidence_score`
- `signals.long.confidence_score`
- `signals.short.confidence_score`
- `confidence_components_by_side`

## 3. Where Confidence Scores Are Loaded

Confidence is loaded in two paths:

- Runtime summary in `src/cli/run_paper.py`
  - `_record_confidence(...)` reads `payload["signals"][side]["confidence_score"]`.
  - `_summary_confidence_stats(...)` aggregates `count`, `min`, `max`, `average`, side stats, regime stats, and planned trade stats.
  - `_summary_dict(...)` writes `confidence_statistics` into the `paper_run_complete` journal payload.

- Report generation helpers in `src/cli/run_paper.py`
  - `confidence_statistics_from_payloads(...)` reads nested `signals.*.confidence_score` for signal-evaluation payloads.
  - It reads top-level `confidence_score` for `planned_trade` payloads.
  - `signal_statistics_report_markdown(...)` renders those aggregates.

There is no separate production report script in `scripts/`; the existing report file mirrors these JSON fields.

## 4. Whether Confidence Is Being Overwritten

No overwrite was found.

Evidence from the latest clean run:

- `signal_evaluated` rows: 72
- side-level confidence samples: 144
- missing nested confidence fields: 0
- top-level rejected-payload mismatch against max side confidence: 0
- non-zero side confidence samples: 0

`build_signal_evaluation_payload(...)` derives the top-level `confidence_score` from the selected side when a signal fires, otherwise from the max of long and short side confidence. It does not rewrite the nested side scores. In this clean run, both side scores were already `0.0`, so the top-level value was also `0.0`.

## 5. Whether Confidence Defaults To Zero

Yes, for blocked signal decisions.

This is explicit in both signal models:

- long `_blocked(...)`: `confidence_score=0.0`
- short `_blocked(...)`: `confidence_score=0.0`
- paper telemetry accessors also use defensive fallback `float(_get(..., "confidence_score", 0.0) or 0.0)`, but the observed zeroes were not caused by this fallback.

The fallback would hide a missing field as zero in paper telemetry, but the clean SQLite run had no missing nested side confidence fields.

## 6. Whether Confidence Is Missing From Valid Signals

No evidence of missing confidence from valid signals was found.

The latest clean run had no valid signals, so it cannot prove live valid-signal coverage from production data. Unit coverage in `tests/unit/test_paper_runner.py` constructs a valid short signal with `confidence_score=87.5` and verifies that it persists at top level and under `signals.short.confidence_score`.

Based on code inspection, valid long and short paths always populate `SignalDecision.confidence_score` before persistence.

## 7. Whether Report Generation Reads The Correct Fields

Yes for final confidence.

`confidence_statistics_from_payloads(...)` reads:

- `signals.long.confidence_score`
- `signals.short.confidence_score`
- planned-trade top-level `confidence_score`

That is the correct field set for final/accepted-signal confidence telemetry. It is not sufficient for candidate quality or near-miss analysis because no candidate confidence field exists yet.

## 8. Root Cause Of Average Confidence = 0.00

Root cause: the confidence analytics averaged final `SignalDecision.confidence_score`, and every evaluated side was rejected. Rejected long and short decisions intentionally carry `confidence_score=0.0`.

Latest clean run evidence:

- signal evaluations: 72
- side-level confidence samples: 144
- valid signals: 0
- planned trades: 0
- non-zero confidence scores: 0
- min confidence: 0.0
- max confidence: 0.0
- average confidence: 0.0
- completion row 209 `confidence_statistics.count`: 144
- completion row 209 `confidence_statistics.average`: 0.0

This is not a SQLite persistence defect, JSON serialization defect, field loading defect, or report field-selection defect.

## 9. Is The TOO STRICT Conclusion Trustworthy?

Only partially.

Supported:

- The clean run produced zero valid signals and zero planned trades.
- Rejection reason telemetry is present and internally consistent.
- Component telemetry indicates the dominant blocks were regime restrictions, strict CHOP long eligibility, long trend/squeeze gates, and short downside-breakdown gating.
- The conclusion that the bot did not trade in that run is trustworthy.

Not fully supported:

- The `0.00` average confidence is not evidence of low near-miss quality.
- The current confidence field cannot distinguish a hard reject from a candidate that passed several gates.
- Therefore `TOO STRICT` is supported by zero valid signals and rejection reasons, but not by average confidence.

## Fix Assessment

Fix required: yes, if confidence telemetry is expected to measure candidate quality, near misses, or "almost valid" signals.

Files requiring changes for that fix:

- `src/cli/run_paper.py`
- `tests/unit/test_paper_runner.py`
- any report generator that consumes `confidence_score` as candidate quality
- optionally `docs/CONFIDENCE_ANALYSIS.md` after the corrected telemetry exists

Recommended direction:

- Keep strategy and risk behavior unchanged.
- Keep `SignalDecision.confidence_score` as final confidence if desired.
- Add paper-only `candidate_confidence_score` and `final_confidence_score` fields.
- Derive candidate confidence from `rules_passed`, `rules_failed`, and component pass/fail telemetry.
- Update reports to use candidate confidence for near-miss analysis and final confidence for accepted-signal quality.

## Validation

Validation commands requested:

- `uv run python -m compileall src tests scripts`
- `uv run pytest tests/ -v`

Result:

- compileall: PASS
- pytest: PASS, 111 passed
- short paper validation session: not run; not needed because SQLite/code audit isolated the telemetry cause

Validation output is saved in `logs/confidence_telemetry_audit_validation.txt`.
