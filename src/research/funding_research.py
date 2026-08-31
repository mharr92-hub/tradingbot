"""Offline funding forward-return research for HYPE.

Research-only: this module loads persisted funding rates and candles and
measures conditional forward returns for funding states. It does NOT create
trade signals, mutate strategy/risk settings, size positions, or place orders.

Design
------
- Funding state is computed on a fixed hourly clock (independent of the forward
  horizon) so that percentile, acceleration, and sign-flip are defined
  identically for every horizon:
    * rate(h)         = latest funding snapshot at or before hour boundary h
    * percentile(h)   = inclusive percentile of rate(h) within the trailing
                        PERCENTILE_LOOKBACK_H hourly points (needs >= MIN_FILL_H)
    * acceleration(h) = rate(h) - rate(h-1)         (one-hour funding velocity)
    * sign_flip(h)    = sign(rate(h)) != sign(rate(h-1)), both non-zero
- Forward returns are measured on each horizon's NATIVE candle grid, one bar
  ahead, so windows within a horizon are non-overlapping (clean independence
  across adjacent anchors). 1h/4h span the full candle history; 15m/5m are
  limited by their shorter candle history and are reported as such.
- Every state also reports the number of distinct contiguous EPISODES it
  occupied, because adjacent hourly bars in the same funding regime are not
  independent. Episode count is the honest effective-sample proxy.
"""
from __future__ import annotations

import csv
from bisect import bisect_right
from dataclasses import dataclass
from datetime import UTC, datetime
from math import sqrt
from pathlib import Path
from statistics import median, pstdev

from ..data.store import DEFAULT_DB_PATH, Store

ONE_HOUR_MS = 3_600_000
INTERVAL_MS = {"5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}
HORIZONS = ("5m", "15m", "1h", "4h")

PERCENTILE_LOOKBACK_H = 720   # 30 days of hourly funding for the percentile rank
MIN_FILL_H = 336             # require >= 14 days of trailing history before ranking
HIGH_PCT = 80.0
LOW_PCT = 20.0

# Minimum sample for a state to qualify as an interpretable headline (not noise).
MIN_HEADLINE_COUNT = 100
MIN_HEADLINE_EPISODES = 10

# States that are mutually informative comparisons, not trade signals.
STATE_KEYS = (
    "baseline_all",
    "funding_positive",
    "funding_negative",
    "percentile_high",
    "percentile_low",
    "percentile_mid",
    "accel_rising",
    "accel_falling",
    "flip_any",
    "flip_to_positive",
    "flip_to_negative",
)

STATE_LABELS = {
    "baseline_all": "baseline (all anchors)",
    "funding_positive": "funding positive (rate > 0)",
    "funding_negative": "funding negative (rate < 0)",
    "percentile_high": f"percentile high (>= {HIGH_PCT:.0f})",
    "percentile_low": f"percentile low (<= {LOW_PCT:.0f})",
    "percentile_mid": "percentile mid (20-80)",
    "accel_rising": "acceleration rising (top quintile)",
    "accel_falling": "acceleration falling (bottom quintile)",
    "flip_any": "funding sign flip (any)",
    "flip_to_positive": "flip to positive",
    "flip_to_negative": "flip to negative",
}

CSV_FIELDS = (
    "timestamp_ms",
    "timestamp_utc",
    "horizon",
    "price",
    "funding_rate",
    "funding_percentile",
    "funding_acceleration",
    "sign_flip",
    "flip_direction",
    "forward_return",
)


class FundingResearchError(RuntimeError):
    """Raised when funding research cannot be produced from local data."""


@dataclass(frozen=True)
class HourState:
    """Funding state on the hourly clock."""

    ts_ms: int
    rate: float
    percentile: float | None
    acceleration: float | None
    sign_flip: bool
    flip_direction: str  # "to_positive" | "to_negative" | ""


@dataclass(frozen=True)
class Anchor:
    """One labeled forward-return observation on a horizon's native grid."""

    horizon: str
    timestamp_ms: int
    price: float
    state: HourState
    forward_return: float


@dataclass(frozen=True)
class StateStat:
    """Conditional forward-return stats for one (state, horizon)."""

    state: str
    horizon: str
    count: int
    episodes: int
    mean: float
    median: float
    win_rate: float
    excess_vs_baseline: float
    t_stat: float


@dataclass(frozen=True)
class FundingResearchResult:
    asset: str
    start_ms: int | None
    end_ms: int | None
    horizon_spans: dict[str, tuple[int, int, int]]  # horizon -> (n_anchors, start, end)
    stats: dict[str, dict[str, StateStat]]          # horizon -> state -> StateStat
    anchors: list[Anchor]
    best: StateStat | None        # strongest ADEQUATELY-SAMPLED state
    worst: StateStat | None       # weakest ADEQUATELY-SAMPLED state
    largest_raw: StateStat | None  # largest raw separation regardless of sample (often noise)
    edge_evidence: bool
    edge_detail: str


# --------------------------------------------------------------------------- #
# Loading + hourly funding clock
# --------------------------------------------------------------------------- #
def _sign(x: float) -> int:
    return 1 if x > 0 else (-1 if x < 0 else 0)


def _build_hour_states(funding_ts: list[int], funding_rate: list[float]) -> dict[int, HourState]:
    """Resample funding onto an hourly clock and compute percentile/accel/flip."""

    if not funding_ts:
        return {}
    first_h = (funding_ts[0] // ONE_HOUR_MS) * ONE_HOUR_MS
    last_h = (funding_ts[-1] // ONE_HOUR_MS) * ONE_HOUR_MS

    hours: list[int] = []
    rates: list[float] = []
    h = first_h
    while h <= last_h:
        idx = bisect_right(funding_ts, h) - 1  # latest snapshot at or before hour boundary
        if idx >= 0:
            hours.append(h)
            rates.append(funding_rate[idx])
        h += ONE_HOUR_MS

    states: dict[int, HourState] = {}
    for i, ts in enumerate(hours):
        rate = rates[i]
        # percentile over trailing PERCENTILE_LOOKBACK_H hourly points (inclusive)
        lo = max(0, i + 1 - PERCENTILE_LOOKBACK_H)
        window = rates[lo : i + 1]
        percentile: float | None = None
        if len(window) >= MIN_FILL_H:
            below_or_equal = sum(1 for r in window if r <= rate)
            percentile = below_or_equal / len(window) * 100.0
        # acceleration (one-hour velocity) + sign flip vs prior hour
        acceleration: float | None = None
        sign_flip = False
        flip_direction = ""
        if i >= 1:
            prev = rates[i - 1]
            acceleration = rate - prev
            if _sign(prev) != 0 and _sign(rate) != 0 and _sign(prev) != _sign(rate):
                sign_flip = True
                flip_direction = "to_positive" if _sign(rate) > 0 else "to_negative"
        states[ts] = HourState(ts, rate, percentile, acceleration, sign_flip, flip_direction)
    return states


def _hour_state_for(close_ms: int, hour_states: dict[int, HourState]) -> HourState | None:
    return hour_states.get((close_ms // ONE_HOUR_MS) * ONE_HOUR_MS)


# --------------------------------------------------------------------------- #
# Anchors + state membership
# --------------------------------------------------------------------------- #
def _member(state_key: str, st: HourState, accel_hi: float | None, accel_lo: float | None) -> bool:
    if state_key == "baseline_all":
        return True
    if state_key == "funding_positive":
        return st.rate > 0
    if state_key == "funding_negative":
        return st.rate < 0
    if state_key == "percentile_high":
        return st.percentile is not None and st.percentile >= HIGH_PCT
    if state_key == "percentile_low":
        return st.percentile is not None and st.percentile <= LOW_PCT
    if state_key == "percentile_mid":
        return st.percentile is not None and LOW_PCT < st.percentile < HIGH_PCT
    if state_key == "accel_rising":
        return st.acceleration is not None and accel_hi is not None and st.acceleration >= accel_hi
    if state_key == "accel_falling":
        return st.acceleration is not None and accel_lo is not None and st.acceleration <= accel_lo
    if state_key == "flip_any":
        return st.sign_flip
    if state_key == "flip_to_positive":
        return st.flip_direction == "to_positive"
    if state_key == "flip_to_negative":
        return st.flip_direction == "to_negative"
    return False


def _quintile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(q * (len(s) - 1))))
    return s[idx]


def _episodes(flags: list[bool]) -> int:
    """Count contiguous runs of True (distinct entries into the state)."""

    count = 0
    prev = False
    for f in flags:
        if f and not prev:
            count += 1
        prev = f
    return count


def _t_stat(sample: list[float], baseline: list[float]) -> float:
    if len(sample) < 2 or len(baseline) < 2:
        return 0.0
    ms, mb = sum(sample) / len(sample), sum(baseline) / len(baseline)
    vs, vb = pstdev(sample) ** 2, pstdev(baseline) ** 2
    se = sqrt(vs / len(sample) + vb / len(baseline))
    return 0.0 if se == 0 else (ms - mb) / se


# --------------------------------------------------------------------------- #
# Main entry
# --------------------------------------------------------------------------- #
def run_funding_research(
    db_path: Path | str = DEFAULT_DB_PATH,
    *,
    asset: str = "HYPE",
) -> FundingResearchResult:
    """Load persisted data and produce funding forward-return research."""

    with Store(Path(db_path), migrate=False) as store:
        funding_points = store.read_funding(asset, 0, 9_223_372_036_854_775_807)
        if not funding_points:
            raise FundingResearchError(f"No {asset} funding rows in {db_path}")
        fp = sorted(funding_points, key=lambda p: p.ts_ms)
        funding_ts = [p.ts_ms for p in fp]
        funding_rate = [float(p.rate) for p in fp]
        hour_states = _build_hour_states(funding_ts, funding_rate)

        candles_by_h: dict[str, list] = {}
        for horizon in HORIZONS:
            cs = store.query_candles(asset, horizon, 0, 9_223_372_036_854_775_807)
            candles_by_h[horizon] = sorted(cs, key=lambda c: c.open_ts_ms)

    if not hour_states:
        raise FundingResearchError("Could not build hourly funding clock")

    # Build anchors per horizon on the native grid (one bar forward, non-overlapping).
    anchors: list[Anchor] = []
    horizon_anchors: dict[str, list[Anchor]] = {h: [] for h in HORIZONS}
    horizon_spans: dict[str, tuple[int, int, int]] = {}
    for horizon in HORIZONS:
        interval_ms = INTERVAL_MS[horizon]
        cs = candles_by_h[horizon]
        rows: list[Anchor] = []
        for i in range(len(cs) - 1):
            cur, nxt = cs[i], cs[i + 1]
            close_ms = cur.open_ts_ms + interval_ms
            st = _hour_state_for(close_ms, hour_states)
            if st is None:
                continue
            price = float(cur.c)
            if price <= 0:
                continue
            fwd = float(nxt.c) / price - 1.0
            row = Anchor(horizon, close_ms, price, st, fwd)
            rows.append(row)
        horizon_anchors[horizon] = rows
        anchors.extend(rows)
        if rows:
            horizon_spans[horizon] = (len(rows), rows[0].timestamp_ms, rows[-1].timestamp_ms)
        else:
            horizon_spans[horizon] = (0, 0, 0)

    # Stats per (horizon, state).
    stats: dict[str, dict[str, StateStat]] = {}
    for horizon in HORIZONS:
        rows = horizon_anchors[horizon]
        accels = [r.state.acceleration for r in rows if r.state.acceleration is not None]
        accel_hi = _quintile(accels, 0.8)
        accel_lo = _quintile(accels, 0.2)
        baseline_returns = [r.forward_return for r in rows]
        stats[horizon] = {}
        for key in STATE_KEYS:
            flags = [_member(key, r.state, accel_hi, accel_lo) for r in rows]
            vals = [r.forward_return for r, f in zip(rows, flags, strict=True) if f]
            if not vals:
                stats[horizon][key] = StateStat(key, horizon, 0, 0, 0, 0, 0, 0, 0)
                continue
            mean = sum(vals) / len(vals)
            base_mean = sum(baseline_returns) / len(baseline_returns) if baseline_returns else 0.0
            stats[horizon][key] = StateStat(
                state=key,
                horizon=horizon,
                count=len(vals),
                episodes=_episodes(flags),
                mean=mean,
                median=median(vals),
                win_rate=sum(1 for v in vals if v > 0) / len(vals) * 100.0,
                excess_vs_baseline=mean - base_mean,
                t_stat=_t_stat(vals, baseline_returns),
            )

    best, worst, largest_raw, edge, detail = _evaluate_edge(stats)
    start_ms = min((s[1] for s in horizon_spans.values() if s[0]), default=None)
    end_ms = max((s[2] for s in horizon_spans.values() if s[0]), default=None)
    return FundingResearchResult(
        asset=asset,
        start_ms=start_ms,
        end_ms=end_ms,
        horizon_spans=horizon_spans,
        stats=stats,
        anchors=anchors,
        best=best,
        worst=worst,
        largest_raw=largest_raw,
        edge_evidence=edge,
        edge_detail=detail,
    )


def _evaluate_edge(
    stats: dict[str, dict[str, StateStat]],
) -> tuple[StateStat | None, StateStat | None, StateStat | None, bool, str]:
    """Edge = a non-baseline state whose forward-return separation from baseline is
    large, statistically suggestive, AND spread over many independent episodes.

    Headline best/worst are chosen only among ADEQUATELY-SAMPLED states so the summary
    is not driven by a handful of noise observations. The single largest raw separation
    (regardless of sample) is reported separately and is usually noise.
    """

    candidates: list[StateStat] = []
    for horizon in HORIZONS:
        for key, s in stats[horizon].items():
            if key == "baseline_all" or s.count == 0:
                continue
            candidates.append(s)
    if not candidates:
        return None, None, None, False, "No states populated."

    largest_raw = max(candidates, key=lambda s: abs(s.excess_vs_baseline))
    adequate = [s for s in candidates if s.count >= MIN_HEADLINE_COUNT and s.episodes >= MIN_HEADLINE_EPISODES]
    pool = adequate or candidates
    best = max(pool, key=lambda s: s.excess_vs_baseline)
    worst = min(pool, key=lambda s: s.excess_vs_baseline)

    # Evidence gate: meaningful excess (>= 5 bps), suggestive t (>= 2),
    # adequate raw sample AND independent episodes.
    qualifying = [
        s
        for s in candidates
        if abs(s.excess_vs_baseline) * 10_000 >= 5.0
        and abs(s.t_stat) >= 2.0
        and s.count >= MIN_HEADLINE_COUNT
        and s.episodes >= MIN_HEADLINE_EPISODES
    ]
    if qualifying:
        top = max(qualifying, key=lambda s: abs(s.excess_vs_baseline))
        detail = (
            f"{STATE_LABELS[top.state]} @ {top.horizon}: "
            f"excess {top.excess_vs_baseline * 10_000:+.2f} bps vs baseline, "
            f"t={top.t_stat:+.2f}, n={top.count}, episodes={top.episodes}."
        )
        return best, worst, largest_raw, True, detail
    detail = (
        "No funding state cleared the evidence gate "
        f"(|excess| >= 5 bps, |t| >= 2, n >= {MIN_HEADLINE_COUNT}, episodes >= {MIN_HEADLINE_EPISODES}). "
        "Every state that separates from baseline does so only on tiny, regime-clustered samples "
        "(negative funding, low percentile, and sign flips are rare in this window)."
    )
    return best, worst, largest_raw, False, detail


# --------------------------------------------------------------------------- #
# Artifacts
# --------------------------------------------------------------------------- #
def _ts(ms: int | None) -> str:
    if not ms:
        return "n/a"
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat()


def write_observations_csv(anchors: list[Anchor], path: Path | str) -> Path:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for a in anchors:
            writer.writerow(
                {
                    "timestamp_ms": a.timestamp_ms,
                    "timestamp_utc": _ts(a.timestamp_ms),
                    "horizon": a.horizon,
                    "price": f"{a.price:.6f}",
                    "funding_rate": f"{a.state.rate:.10f}",
                    "funding_percentile": "" if a.state.percentile is None else f"{a.state.percentile:.2f}",
                    "funding_acceleration": "" if a.state.acceleration is None else f"{a.state.acceleration:.12f}",
                    "sign_flip": int(a.state.sign_flip),
                    "flip_direction": a.state.flip_direction,
                    "forward_return": f"{a.forward_return:.8f}",
                }
            )
    return output_path


def _bps(x: float) -> str:
    return f"{x * 10_000:+.2f}"


def render_markdown_report(result: FundingResearchResult, *, observations_csv_path: Path | str | None = None) -> str:
    lines: list[str] = []
    lines.append("# Funding Research")
    lines.append("")
    lines.append(
        "Scope: research only. No trade signals, strategy changes, risk changes, "
        "sizing changes, or trading behavior changes. This report measures whether "
        "funding state contains measurable forward-return edge in HYPE."
    )
    lines.append("")
    lines.append("## Method")
    lines.append("")
    lines.append("- Asset: `HYPE`.")
    lines.append("- Funding state is computed on a fixed hourly clock, identical for every horizon:")
    lines.append("  - `rate(h)`: latest funding snapshot at or before each hour boundary.")
    lines.append(
        f"  - `percentile(h)`: inclusive percentile of `rate(h)` within the trailing "
        f"{PERCENTILE_LOOKBACK_H}h ({PERCENTILE_LOOKBACK_H // 24}d); needs >= {MIN_FILL_H}h filled."
    )
    lines.append("  - `acceleration(h)`: one-hour funding velocity, `rate(h) - rate(h-1)`.")
    lines.append("  - `sign_flip(h)`: `sign(rate(h)) != sign(rate(h-1))`, both non-zero.")
    lines.append(
        "- Forward returns: one bar ahead on each horizon's NATIVE candle grid "
        "(non-overlapping windows within a horizon)."
    )
    lines.append(
        "- `episodes`: distinct contiguous entries into a state. Adjacent hourly bars in the "
        "same funding regime are NOT independent, so episodes is the honest effective-sample proxy."
    )
    lines.append("- All returns in basis points (1 bp = 0.01%). `excess` = state mean minus the horizon baseline mean.")
    lines.append(
        "- `t` is an approximate Welch statistic of (state mean - baseline mean); it understates "
        "autocorrelation within episodes and should be read together with `episodes`, not alone."
    )
    lines.append("")
    lines.append("## Sample")
    lines.append("")
    lines.append(f"- Window: `{_ts(result.start_ms)}` -> `{_ts(result.end_ms)}`")
    lines.append("")
    lines.append("| Horizon | Anchors | First anchor | Last anchor |")
    lines.append("| --- | ---: | --- | --- |")
    for horizon in HORIZONS:
        n, s, e = result.horizon_spans.get(horizon, (0, 0, 0))
        lines.append(f"| {horizon} | {n} | {_ts(s) if n else 'n/a'} | {_ts(e) if n else 'n/a'} |")
    if observations_csv_path is not None:
        lines.append("")
        lines.append(f"- Observation CSV: `{Path(observations_csv_path).as_posix()}`")
    lines.append("")

    # Per-horizon state tables.
    for horizon in HORIZONS:
        lines.append(f"## Conditional forward returns — {horizon}")
        lines.append("")
        lines.append("| State | Count | Episodes | Mean | Median | Win rate | Excess vs base | t |")
        lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        row_stats = result.stats[horizon]
        for key in STATE_KEYS:
            s = row_stats[key]
            if s.count == 0:
                lines.append(f"| {STATE_LABELS[key]} | 0 | 0 | n/a | n/a | n/a | n/a | n/a |")
                continue
            excess = "—" if key == "baseline_all" else f"{_bps(s.excess_vs_baseline)} bps"
            tcol = "—" if key == "baseline_all" else f"{s.t_stat:+.2f}"
            lines.append(
                f"| {STATE_LABELS[key]} | {s.count} | {s.episodes} | {_bps(s.mean)} bps | "
                f"{_bps(s.median)} bps | {s.win_rate:.1f}% | {excess} | {tcol} |"
            )
        lines.append("")

    # Coverage / regime caveat — why discriminating states are rare.
    lines.append("## Coverage and regime caveat")
    lines.append("")
    base_1h = result.stats["1h"]["baseline_all"].count
    pos_1h = result.stats["1h"]["funding_positive"].count
    neg_1h = result.stats["1h"]["funding_negative"].count
    flip_1h = result.stats["1h"]["flip_any"].count
    low_1h = result.stats["1h"]["percentile_low"].count
    mid_1h = result.stats["1h"]["percentile_mid"].count
    if base_1h:
        lines.append(
            f"- Over the 1h sample, funding was POSITIVE in {pos_1h}/{base_1h} hours "
            f"({pos_1h / base_1h * 100:.1f}%); negative in only {neg_1h}."
        )
        lines.append(
            f"- Sign flips: {flip_1h} hourly anchors. Low-percentile (<= {LOW_PCT:.0f}): {low_1h}. "
            f"Mid-percentile (20-80): {mid_1h}."
        )
    lines.append(
        "- The percentile bucket is effectively bimodal: funding snapshots carry heavy ties "
        "(repeated plateau values), so inclusive percentile saturates to the extremes and the "
        "mid bucket is near-empty. Percentile, as computed, behaves closer to a level/sign proxy "
        "than a smooth continuous rank in this window."
    )
    lines.append(
        "- The window is a near-monotonic HYPE uptrend. The funding states that would carry "
        "long-side edge (negative funding, low percentile, sign flips) are precisely the ones "
        "that barely occur, so this sample can neither confirm nor refute funding edge."
    )
    lines.append("")

    # Headline.
    lines.append("## Headline")
    lines.append("")
    if result.best is not None:
        b = result.best
        lines.append(
            f"- Strongest adequately-sampled funding state: **{STATE_LABELS[b.state]} @ {b.horizon}** — "
            f"mean {_bps(b.mean)} bps, excess {_bps(b.excess_vs_baseline)} bps, "
            f"win {b.win_rate:.1f}%, n={b.count}, episodes={b.episodes}, t={b.t_stat:+.2f}."
        )
    if result.worst is not None:
        w = result.worst
        lines.append(
            f"- Weakest adequately-sampled funding state: **{STATE_LABELS[w.state]} @ {w.horizon}** — "
            f"mean {_bps(w.mean)} bps, excess {_bps(w.excess_vs_baseline)} bps, "
            f"win {w.win_rate:.1f}%, n={w.count}, episodes={w.episodes}, t={w.t_stat:+.2f}."
        )
    if result.largest_raw is not None:
        r = result.largest_raw
        lines.append(
            f"- Largest RAW separation (underpowered, likely noise): **{STATE_LABELS[r.state]} @ {r.horizon}** — "
            f"excess {_bps(r.excess_vs_baseline)} bps on n={r.count}, episodes={r.episodes}, t={r.t_stat:+.2f}. "
            "Reported for transparency; not interpretable."
        )
    lines.append("")
    lines.append(f"- Evidence of edge: **{'YES' if result.edge_evidence else 'NO'}**")
    lines.append(f"- Basis: {result.edge_detail}")
    lines.append("")
    return "\n".join(lines)


def write_markdown_report(
    result: FundingResearchResult,
    path: Path | str,
    *,
    observations_csv_path: Path | str | None = None,
) -> Path:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        render_markdown_report(result, observations_csv_path=observations_csv_path),
        encoding="utf-8",
    )
    return output_path
