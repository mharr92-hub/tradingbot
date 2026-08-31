"""V2 research: liquidation study, ablation, old vs V2, process quality.

If liquidation history is too thin, report N and do NOT promote. Never invent PF.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..data.store import DEFAULT_DB_PATH, Store
from ..policy.rejection import RejectionReason
from ..research.books.rejected_generic import HISTORICAL_NOTE, STATUS
from .evaluate import evaluate_v2
from .liquidation import evaluate_liquidation, forward_horizon_returns
from .util import get

Recommendation = str  # REJECT | RESEARCH_MORE | PAPER_READY | SMALL_LIVE_READY
MIN_PROMOTE_N = 40


@dataclass
class V2ResearchReport:
    """Honest research bundle. Empty studies stay empty."""

    paper_only: bool = True
    live_execution: bool = False
    recommendation: Recommendation = "RESEARCH_MORE"
    recommendation_reason: str = ""
    missing_data: list[str] = field(default_factory=list)
    books: dict[str, dict[str, Any]] = field(default_factory=dict)
    combined: dict[str, Any] = field(default_factory=dict)
    rejected_generic: dict[str, Any] = field(default_factory=dict)
    liquidation_study: dict[str, Any] = field(default_factory=dict)
    ablation: dict[str, Any] = field(default_factory=dict)
    walk_forward: dict[str, Any] = field(default_factory=dict)
    process_quality: dict[str, Any] = field(default_factory=dict)
    rejection_counts: dict[str, int] = field(default_factory=dict)
    fixture_histogram: dict[str, Any] = field(default_factory=dict)
    how_to_run: list[str] = field(default_factory=list)


def classify_recommendation(
    *,
    oos_n: int,
    oos_pf: float | None,
    oos_beats_baseline: bool,
    data_missing: bool,
    in_sample_pf: float | None = None,
) -> tuple[Recommendation, str]:
    """Never SMALL_LIVE_READY just because in-sample PF > 1.5."""

    if data_missing:
        return "RESEARCH_MORE", "required datasets missing; machinery is fail-closed"
    if oos_n < MIN_PROMOTE_N:
        return "RESEARCH_MORE", f"OOS N={oos_n} below {MIN_PROMOTE_N}; do not promote"
    if oos_pf is None or oos_pf < 1.0 or not oos_beats_baseline:
        return "REJECT", "OOS does not beat baselines after costs"
    if oos_pf < 1.5:
        return "RESEARCH_MORE", "OOS PF below 1.5; keep paper-only"
    if in_sample_pf is not None and in_sample_pf > 1.5 and (oos_pf is None or oos_pf < 1.2):
        return "RESEARCH_MORE", "in-sample PF>1.5 is not evidence; OOS is weak"
    return "PAPER_READY", "OOS beats baselines with reported N; still not live"


def run_v2_research(
    *,
    db_path: Path | str = DEFAULT_DB_PATH,
    inject_quality: bool = False,
    snapshots: list[dict[str, Any]] | None = None,
    include_fixtures: bool = False,
) -> V2ResearchReport:
    """Run books + studies. Snapshots enable unit tests without SQLite liq history."""

    report = V2ResearchReport(
        how_to_run=[
            "uv run -m src.cli.run_v2",
            "uv run -m src.cli.run_books --all",
            "uv run -m src.cli.run_backtest  # REJECTED_GENERIC historical path",
        ]
    )
    path = Path(db_path)
    missing: list[str] = []
    liq_count = 0
    if path.exists():
        try:
            with Store(path) as store:
                liq_report = store.liquidation_collection_report()
                liq_count = int(liq_report.row_count)
                report.liquidation_study["collection"] = {
                    "row_count": liq_report.row_count,
                    "estimated_days_collected": liq_report.estimated_days_collected,
                    "ready_for_cluster_analysis": liq_report.ready_for_cluster_analysis,
                    "markets": list(liq_report.markets),
                }
                if liq_count <= 0:
                    missing.append("liquidation_events")
        except Exception as exc:
            missing.append(f"liquidation_store:{type(exc).__name__}")
    else:
        missing.append("sqlite_db")
        missing.append("liquidation_events")

    from ..backtest.books import BookBacktest
    from ..backtest.costs import CostsConfig

    runner = BookBacktest()
    costs = CostsConfig()
    book_reports: dict[str, Any] = {}
    if path.exists() or inject_quality:
        try:
            book_reports = runner.run_all(db_path=path, costs=costs, inject_quality=inject_quality)
        except Exception as exc:
            missing.append(f"book_backtest:{type(exc).__name__}")

    for name, book in book_reports.items():
        report.books[name] = {
            "n": book.metrics.get("n", 0),
            "metrics": book.metrics,
            "oos": book.oos_metrics,
            "is": book.is_metrics,
            "missing_data": book.missing_data,
            "message": book.message,
        }
        missing.extend(item for item in book.missing_data if item not in missing)

    report.rejected_generic = {"status": STATUS, "note": HISTORICAL_NOTE, "compare": "run make legacy-backtest"}
    report.missing_data = list(dict.fromkeys(missing))

    if snapshots:
        report.rejection_counts = dict(_rejection_histogram(snapshots))
        report.process_quality = process_quality_stats(snapshots)
        report.ablation = ablation_table(snapshots)
        report.liquidation_study["forward"] = liquidation_forward_study(snapshots)
    else:
        if liq_count < 30:
            report.liquidation_study["status"] = "N_INSUFFICIENT"
            report.liquidation_study["note"] = (
                "Liquidation history is too thin for forward-return tables. "
                "Do not promote magnitude-alone or flip hypotheses."
            )
            report.walk_forward = {"status": "BLOCKED_ON_DATA"}
        if include_fixtures:
            from .paper_fixtures import rejection_battery

            fixture_snaps = [snap for _, _, snap in rejection_battery()]
            report.ablation = ablation_table(fixture_snaps)
            report.ablation["source"] = "in-repo paper fixtures (not historical SQLite fills)"
        elif liq_count < 30:
            report.ablation = {
                "status": "BLOCKED_ON_DATA",
                "missing": report.missing_data,
                "required_variants": [
                    "htf_1h_exec_15m_with_flip",
                    "htf_1h_exec_15m_without_flip",
                ],
                "sibling": "v2_5m",
                "note": (
                    "without-flip is generic 1h+15m trend; expected to lose vs drift; "
                    "not a live book"
                ),
            }

    oos_n = sum(int((row.get("oos") or {}).get("n") or 0) for row in report.books.values())
    oos_pf = None
    rec, reason = classify_recommendation(
        oos_n=oos_n,
        oos_pf=oos_pf,
        oos_beats_baseline=False,
        data_missing=bool(report.missing_data),
    )
    # Fixture-only snapshots can still be RESEARCH_MORE; never SMALL_LIVE_READY here.
    if rec == "SMALL_LIVE_READY":
        rec, reason = "PAPER_READY", "live is disabled; paper-ready is the ceiling in this PR"
    report.recommendation = rec
    report.recommendation_reason = reason
    report.combined = {
        "n": sum(int(row.get("n") or 0) for row in report.books.values()),
        "oos_n": oos_n,
        "note": "combined is a paper report, not a live portfolio",
    }
    if include_fixtures:
        report.fixture_histogram = evaluate_fixture_battery()
        if not report.rejection_counts:
            report.rejection_counts = dict(report.fixture_histogram.get("counts") or {})
    return report


def evaluate_fixture_battery() -> dict[str, Any]:
    """Run the in-repo V2 snap battery. This is a gate histogram, not a fill backtest."""

    from .paper_fixtures import rejection_battery

    counts: Counter[str] = Counter()
    cases: list[dict[str, Any]] = []
    for label, book, snap in rejection_battery():
        candidate = evaluate_v2(snap, book=book, enabled=True)
        counts[candidate.rejection_reason.value] += 1
        cases.append(
            {
                "label": label,
                "book": book,
                "symbol": candidate.symbol,
                "eligible": candidate.eligible,
                "rejection_reason": candidate.rejection_reason.value,
                "missing_data": list(candidate.missing_data),
                "net_basket_r": candidate.net_basket_r,
            }
        )
    return {
        "source": "in-repo paper fixtures (not historical SQLite fills)",
        "n_cases": len(cases),
        "eligible_n": int(counts.get(RejectionReason.ELIGIBLE.value, 0)),
        "counts": dict(counts),
        "cases": cases,
    }


def process_quality_stats(snapshots: list[dict[str, Any]]) -> dict[str, Any]:
    """A rule-perfect -1R is GOOD. A rule-breaking +5R is BAD."""

    good = 0
    bad = 0
    blocked = 0
    for snap in snapshots:
        candidate = evaluate_v2(snap, book=get(snap, "book", None), enabled=True)
        pnl_r = float(get(snap, "realized_r", 0) or 0)
        broke = bool(get(snap, "broke_rules", False))
        if broke and pnl_r > 0:
            bad += 1
        elif candidate.eligible and pnl_r < 0:
            good += 1
        elif not candidate.eligible:
            blocked += 1
            if broke and pnl_r > 0:
                bad += 1
    return {
        "rule_perfect_loss_good": good,
        "rule_breaking_win_bad": bad,
        "rule_perfect_no_trade": blocked,
        "note": "process quality is tracked separately from PnL",
    }


def ablation_table(snapshots: list[dict[str, Any]]) -> dict[str, Any]:
    """1h+15m WITH flip vs WITHOUT flip. Sibling v2_5m kept for ablation. No grid search.

    without-flip is generic 1h+15m trend; expected to lose vs drift. Not a live book.
    Invariants other than the flip gate stay on.
    """

    variants: tuple[tuple[str, str, bool, str], ...] = (
        (
            "htf_1h_exec_15m_with_flip",
            "htf_1h_exec_15m",
            True,
            "primary stack: 1h trend + 15m trade + liquidation flip",
        ),
        (
            "htf_1h_exec_15m_without_flip",
            "htf_1h_exec_15m",
            False,
            "generic 1h+15m trend; expected to lose vs drift; diagnostic only",
        ),
        (
            "v2_5m_with_flip",
            "v2_5m",
            True,
            "sibling full 4h/1h/15m/5m machine; 5m is a mandatory gate",
        ),
    )
    out: dict[str, Any] = {}
    for name, stack, flip, note in variants:
        eligible = 0
        for snap in snapshots:
            candidate = evaluate_v2(
                snap,
                book=get(snap, "book", None),
                enabled=True,
                stack=stack,
                require_flip=flip,
            )
            eligible += int(candidate.eligible)
        out[name] = {
            "eligible_n": eligible,
            "stack": stack,
            "require_flip": flip,
            "note": note,
        }
    out["status"] = "INVARIANTS_NOT_RELAXED"
    out["primary"] = "htf_1h_exec_15m_with_flip"
    return out


def liquidation_forward_study(snapshots: list[dict[str, Any]]) -> dict[str, Any]:
    """After long-liq / short-liq at 90/95/97.5/99, forward horizons WITH vs WITHOUT HTF/reaction."""

    horizons = (1, 3, 6, 12, 48)  # 5m bars: 5m/15m/30m/1h/4h
    buckets: dict[str, list[float]] = {}
    n_events = 0
    for snap in snapshots:
        closes = [float(x) for x in get(snap, "forward_closes", []) or []]
        index = int(get(snap, "event_index", 0) or 0)
        fields = evaluate_liquidation(snap, side=str(get(snap, "side", "long")))
        if fields.percentile is None and not fields.significant:
            continue
        n_events += 1
        fwd = forward_horizon_returns(closes, index, horizons)
        htf = bool(get(snap, "htf_aligned", False))
        reaction = fields.reaction is not None
        for pct in (90.0, 95.0, 97.5, 99.0):
            if fields.percentile is None or fields.percentile < pct:
                continue
            key = f"pct{pct}_htf{int(htf)}_rx{int(reaction)}"
            value = fwd.get("h12")
            if value is not None:
                buckets.setdefault(key, []).append(value)
    if n_events < 30:
        return {"status": "N_INSUFFICIENT", "n": n_events, "hypothesis": "liq+location+response+trend > magnitude alone"}
    return {
        "status": "COMPUTED",
        "n": n_events,
        "buckets": {key: {"n": len(vals), "mean": sum(vals) / len(vals)} for key, vals in buckets.items()},
        "hypothesis": "liq+location+response+trend > magnitude alone",
    }


def _rejection_histogram(snapshots: list[dict[str, Any]]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for snap in snapshots:
        candidate = evaluate_v2(snap, book=get(snap, "book", None), enabled=True)
        counts[candidate.rejection_reason.value] += 1
    counts.setdefault(RejectionReason.ELIGIBLE.value, 0)
    return counts


def report_to_dict(report: V2ResearchReport) -> dict[str, Any]:
    return {
        "paper_only": report.paper_only,
        "live_execution": report.live_execution,
        "recommendation": report.recommendation,
        "recommendation_reason": report.recommendation_reason,
        "missing_data": report.missing_data,
        "books": report.books,
        "combined": report.combined,
        "rejected_generic": report.rejected_generic,
        "liquidation_study": report.liquidation_study,
        "ablation": report.ablation,
        "walk_forward": report.walk_forward,
        "process_quality": report.process_quality,
        "rejection_counts": report.rejection_counts,
        "fixture_histogram": report.fixture_histogram,
        "how_to_run": report.how_to_run,
        "framing": "candidate/edge/EV — not guaranteed",
    }
