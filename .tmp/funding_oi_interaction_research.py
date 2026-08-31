from __future__ import annotations

import csv
import json
import math
import random
import statistics
from bisect import bisect_left
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from src.data.store import Store
from src.indicators.cross_asset import build_cross_asset_context
from src.research.funding_research import HIGH_PCT, LOW_PCT
from src.research.oi_divergence import FIVE_MIN_MS, _FundingLookup, _PointLookup, _asset_regime, classify_oi_divergence

DB_PATH = Path("data/hype.db")
CSV_PATH = Path("data/research/funding_oi_interaction.csv")
DOC_PATH = Path("docs/FUNDING_OI_INTERACTION_RESEARCH.md")
LOG_PATH = Path("logs/funding_oi_interaction_validation.txt")

HORIZONS_MS = {
    "5m": 5 * 60 * 1000,
    "15m": 15 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "4h": 4 * 60 * 60 * 1000,
}

BASE_INTERACTIONS = [
    ("price_up_oi_up__funding_rising", "price up / OI up + funding rising", "price_up_oi_up", "funding_rising"),
    ("price_up_oi_up__funding_falling", "price up / OI up + funding falling", "price_up_oi_up", "funding_falling"),
    (
        "price_down_oi_down__funding_rising",
        "price down / OI down + funding rising",
        "price_down_oi_down",
        "funding_rising",
    ),
    (
        "price_down_oi_down__funding_falling",
        "price down / OI down + funding falling",
        "price_down_oi_down",
        "funding_falling",
    ),
]

FUNDING_STATES = [
    ("all", "all funding states"),
    ("funding_positive", "funding positive"),
    ("funding_negative", "funding negative"),
    ("percentile_high", f"funding percentile high >= {HIGH_PCT:.0f}"),
    ("percentile_low", f"funding percentile low <= {LOW_PCT:.0f}"),
    ("acceleration_rising", "acceleration rising intensity, top quintile"),
    ("acceleration_falling", "acceleration falling intensity, bottom quintile"),
    ("sign_flip_any", "funding sign flip"),
    ("sign_flip_to_positive", "funding sign flip to positive"),
    ("sign_flip_to_negative", "funding sign flip to negative"),
]

BTC_BUCKETS = ["ALL", "BTC_BULLISH", "BTC_BEARISH", "BTC_CHOP"]
RANDOM_DRAWS = 10_000
RANDOM_SEED = 20260602
MIN_HEADLINE_N = 20
MIN_CANDIDATE_N = 30
MIN_READY_N = 100

CSV_FIELDS = [
    "interaction_key",
    "interaction",
    "funding_state",
    "funding_state_label",
    "btc_bucket",
    "horizon",
    "sample_count",
    "mean_return_bps",
    "median_return_bps",
    "win_rate_pct",
    "worst_return_bps",
    "best_return_bps",
    "std_return_bps",
    "unconditional_mean_bps",
    "excess_vs_unconditional_bps",
    "random_baseline_mean_bps",
    "excess_vs_random_bps",
    "random_percentile",
    "beats_baseline",
    "t_stat_vs_unconditional",
]


@dataclass(frozen=True)
class Observation:
    timestamp_ms: int
    price: Decimal
    oi_delta: Decimal
    funding: Decimal | None
    funding_percentile: float | None
    funding_acceleration: Decimal | None
    funding_direction: str
    sign_flip: bool
    flip_direction: str
    btc_regime: str
    btc_bucket: str
    classification: str
    forward_return_bps: dict[str, float | None]


class FundingSignLookup:
    def __init__(self, points: list[Any]) -> None:
        self._points = points
        self._timestamps = [point.ts_ms for point in points]

    def sign_context_at(self, timestamp_ms: int) -> tuple[bool, str]:
        index = bisect_left(self._timestamps, timestamp_ms + 1) - 1
        if index <= 0:
            return False, ""
        latest = self._points[index].rate
        previous = self._points[index - 1].rate
        previous_sign = _sign(previous)
        latest_sign = _sign(latest)
        if previous_sign == 0 or latest_sign == 0 or previous_sign == latest_sign:
            return False, ""
        return True, "to_positive" if latest_sign > 0 else "to_negative"


def _sign(value: Decimal) -> int:
    if value > 0:
        return 1
    if value < 0:
        return -1
    return 0


def _iso_ms(timestamp_ms: int | None) -> str:
    if timestamp_ms is None:
        return "n/a"
    return datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc).isoformat()


def _funding_direction(acceleration: Decimal | None) -> str:
    if acceleration is None:
        return "funding_unknown"
    if acceleration > 0:
        return "funding_rising"
    if acceleration < 0:
        return "funding_falling"
    return "funding_flat"


def _btc_bucket(regime: str) -> str:
    if regime == "BULL":
        return "BTC_BULLISH"
    if regime == "BEAR":
        return "BTC_BEARISH"
    return "BTC_CHOP"


def _quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(q * (len(ordered) - 1))))
    return ordered[index]


def build_observations() -> tuple[list[Observation], dict[str, Any]]:
    with Store(DB_PATH, migrate=False) as store:
        candles = sorted(store.query_candles("HYPE", "5m", 0, 10**18), key=lambda candle: candle.open_ts_ms)
        oi_points = sorted(store.read_open_interest("HYPE", 0, 10**18), key=lambda point: point.ts_ms)
        funding_points = sorted(store.read_funding("HYPE", 0, 10**18), key=lambda point: point.ts_ms)
        btc_candles = [
            *store.query_candles("BTC", "1h", 0, 10**18),
            *store.query_candles("BTC", "4h", 0, 10**18),
        ]

    candle_by_open = {candle.open_ts_ms: candle for candle in candles}
    candle_index = {candle.open_ts_ms: index for index, candle in enumerate(candles)}
    cross_asset = build_cross_asset_context(
        [{"ts_ms": candle.open_ts_ms + FIVE_MIN_MS} for candle in candles],
        btc_candles=btc_candles,
    )
    oi_lookup = _PointLookup(oi_points)
    funding_lookup = _FundingLookup(funding_points)
    funding_sign_lookup = FundingSignLookup(funding_points)

    observations: list[Observation] = []
    skipped_no_previous_candle = 0
    skipped_no_oi = 0
    skipped_no_previous_oi = 0

    for candle in candles:
        previous_candle = candle_by_open.get(candle.open_ts_ms - FIVE_MIN_MS)
        if previous_candle is None:
            skipped_no_previous_candle += 1
            continue

        timestamp_ms = candle.open_ts_ms + FIVE_MIN_MS
        oi = oi_lookup.latest_at(timestamp_ms)
        if oi is None:
            skipped_no_oi += 1
            continue

        previous_oi = oi_lookup.latest_at(previous_candle.open_ts_ms + FIVE_MIN_MS)
        if previous_oi is None:
            skipped_no_previous_oi += 1
            continue

        funding = funding_lookup.latest_at(timestamp_ms)
        analytics = funding_lookup.analytics_at(timestamp_ms)
        acceleration = analytics["acceleration"]
        percentile = analytics["percentile"]
        sign_flip, flip_direction = funding_sign_lookup.sign_context_at(timestamp_ms)
        oi_delta = oi.oi - previous_oi.oi
        classification = classify_oi_divergence(candle.c - previous_candle.c, oi_delta)
        index = candle_index[candle.open_ts_ms]
        btc_regime = _asset_regime(cross_asset["btc_1h_trend_up"][index], cross_asset["btc_4h_trend_up"][index])

        forward_returns: dict[str, float | None] = {}
        for horizon, horizon_ms in HORIZONS_MS.items():
            future = candle_by_open.get(candle.open_ts_ms + horizon_ms)
            if future is None or candle.c <= 0:
                forward_returns[horizon] = None
            else:
                forward_returns[horizon] = float((future.c / candle.c) - Decimal("1")) * 10_000

        observations.append(
            Observation(
                timestamp_ms=timestamp_ms,
                price=candle.c,
                oi_delta=oi_delta,
                funding=None if funding is None else funding.rate,
                funding_percentile=None if percentile is None else float(percentile),
                funding_acceleration=None if acceleration is None else Decimal(str(acceleration)),
                funding_direction=_funding_direction(None if acceleration is None else Decimal(str(acceleration))),
                sign_flip=sign_flip,
                flip_direction=flip_direction,
                btc_regime=btc_regime,
                btc_bucket=_btc_bucket(btc_regime),
                classification=classification,
                forward_return_bps=forward_returns,
            )
        )

    metadata = {
        "hype_5m_count": len(candles),
        "oi_count": len(oi_points),
        "funding_count": len(funding_points),
        "btc_candle_count": len(btc_candles),
        "first_observation_ms": min((row.timestamp_ms for row in observations), default=None),
        "last_observation_ms": max((row.timestamp_ms for row in observations), default=None),
        "latest_hype_5m_ms": max((candle.open_ts_ms for candle in candles), default=None),
        "latest_oi_ms": max((point.ts_ms for point in oi_points), default=None),
        "latest_funding_ms": max((point.ts_ms for point in funding_points), default=None),
        "latest_btc_context_ms": max((candle.open_ts_ms for candle in btc_candles), default=None),
        "skipped_no_previous_candle": skipped_no_previous_candle,
        "skipped_no_oi": skipped_no_oi,
        "skipped_no_previous_oi": skipped_no_previous_oi,
    }
    return observations, metadata


def _state_member(row: Observation, state_key: str, accel_hi: float | None, accel_lo: float | None) -> bool:
    if state_key == "all":
        return True
    if state_key == "funding_positive":
        return row.funding is not None and row.funding > 0
    if state_key == "funding_negative":
        return row.funding is not None and row.funding < 0
    if state_key == "percentile_high":
        return row.funding_percentile is not None and row.funding_percentile >= HIGH_PCT
    if state_key == "percentile_low":
        return row.funding_percentile is not None and row.funding_percentile <= LOW_PCT
    if state_key == "acceleration_rising":
        return (
            row.funding_acceleration is not None
            and accel_hi is not None
            and float(row.funding_acceleration) >= accel_hi
        )
    if state_key == "acceleration_falling":
        return (
            row.funding_acceleration is not None
            and accel_lo is not None
            and float(row.funding_acceleration) <= accel_lo
        )
    if state_key == "sign_flip_any":
        return row.sign_flip
    if state_key == "sign_flip_to_positive":
        return row.flip_direction == "to_positive"
    if state_key == "sign_flip_to_negative":
        return row.flip_direction == "to_negative"
    return False


def _stats(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {
            "n": 0,
            "mean": None,
            "median": None,
            "win": None,
            "worst": None,
            "best": None,
            "std": None,
        }
    return {
        "n": len(values),
        "mean": sum(values) / len(values),
        "median": statistics.median(values),
        "win": sum(1 for value in values if value > 0) / len(values) * 100.0,
        "worst": min(values),
        "best": max(values),
        "std": statistics.stdev(values) if len(values) > 1 else 0.0,
    }


def _welch_t(sample: list[float], baseline: list[float]) -> float | None:
    if len(sample) < 2 or len(baseline) < 2:
        return None
    sample_var = statistics.pstdev(sample) ** 2
    baseline_var = statistics.pstdev(baseline) ** 2
    se = math.sqrt(sample_var / len(sample) + baseline_var / len(baseline))
    if se == 0:
        return None
    return ((sum(sample) / len(sample)) - (sum(baseline) / len(baseline))) / se


def _random_baseline(values: list[float], sample_size: int, seed_key: str) -> dict[str, float | int | None]:
    if sample_size <= 0 or len(values) < sample_size:
        return {"n": 0, "mean": None, "median": None, "percentile": None}
    rng = random.Random(f"{RANDOM_SEED}:{seed_key}")
    means: list[float] = []
    for _ in range(RANDOM_DRAWS):
        sample = rng.sample(values, sample_size)
        means.append(sum(sample) / len(sample))
    return {
        "n": len(means),
        "mean": sum(means) / len(means),
        "median": statistics.median(means),
        "values": means,
    }


def aggregate(observations: list[Observation]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    acceleration_values = [
        float(row.funding_acceleration) for row in observations if row.funding_acceleration is not None
    ]
    accel_hi = _quantile(acceleration_values, 0.8)
    accel_lo = _quantile(acceleration_values, 0.2)

    baselines = {
        horizon: [row.forward_return_bps[horizon] for row in observations if row.forward_return_bps[horizon] is not None]
        for horizon in HORIZONS_MS
    }
    baseline_stats = {horizon: _stats(values) for horizon, values in baselines.items()}
    output_rows: list[dict[str, Any]] = []

    for interaction_key, interaction_label, classification, funding_direction in BASE_INTERACTIONS:
        interaction_rows = [
            row
            for row in observations
            if row.classification == classification and row.funding_direction == funding_direction
        ]
        for state_key, state_label in FUNDING_STATES:
            state_rows = [row for row in interaction_rows if _state_member(row, state_key, accel_hi, accel_lo)]
            for btc_bucket in BTC_BUCKETS:
                if btc_bucket == "ALL":
                    btc_rows = state_rows
                else:
                    btc_rows = [row for row in state_rows if row.btc_bucket == btc_bucket]
                for horizon in HORIZONS_MS:
                    values = [
                        row.forward_return_bps[horizon]
                        for row in btc_rows
                        if row.forward_return_bps[horizon] is not None
                    ]
                    sample_stats = _stats(values)
                    base_mean = baseline_stats[horizon]["mean"]
                    random_stats = _random_baseline(
                        baselines[horizon],
                        int(sample_stats["n"]),
                        f"{interaction_key}:{state_key}:{btc_bucket}:{horizon}",
                    )
                    random_mean = random_stats["mean"]
                    random_values = random_stats.get("values", [])
                    mean = sample_stats["mean"]
                    excess_uncond = None if mean is None or base_mean is None else float(mean) - float(base_mean)
                    excess_random = None if mean is None or random_mean is None else float(mean) - float(random_mean)
                    random_percentile = None
                    if mean is not None and random_values:
                        random_percentile = sum(1 for item in random_values if item <= mean) / len(random_values) * 100.0
                    beats_baseline = (
                        mean is not None
                        and excess_uncond is not None
                        and excess_random is not None
                        and mean > 0
                        and excess_uncond > 0
                        and excess_random > 0
                    )
                    output_rows.append(
                        {
                            "interaction_key": interaction_key,
                            "interaction": interaction_label,
                            "funding_state": state_key,
                            "funding_state_label": state_label,
                            "btc_bucket": btc_bucket,
                            "horizon": horizon,
                            "sample_count": sample_stats["n"],
                            "mean_return_bps": mean,
                            "median_return_bps": sample_stats["median"],
                            "win_rate_pct": sample_stats["win"],
                            "worst_return_bps": sample_stats["worst"],
                            "best_return_bps": sample_stats["best"],
                            "std_return_bps": sample_stats["std"],
                            "unconditional_mean_bps": base_mean,
                            "excess_vs_unconditional_bps": excess_uncond,
                            "random_baseline_mean_bps": random_mean,
                            "excess_vs_random_bps": excess_random,
                            "random_percentile": random_percentile,
                            "beats_baseline": "YES" if beats_baseline else "NO",
                            "t_stat_vs_unconditional": _welch_t(values, baselines[horizon]),
                        }
                    )

    metadata = {
        "accel_hi": accel_hi,
        "accel_lo": accel_lo,
        "baseline_stats": baseline_stats,
        "class_counts": {
            key: sum(1 for row in observations if row.classification == key)
            for key in ("price_up_oi_up", "price_up_oi_down", "price_down_oi_up", "price_down_oi_down", "flat_or_zero_delta")
        },
        "funding_direction_counts": {
            key: sum(1 for row in observations if row.funding_direction == key)
            for key in ("funding_rising", "funding_falling", "funding_flat", "funding_unknown")
        },
        "btc_bucket_counts": {bucket: sum(1 for row in observations if row.btc_bucket == bucket) for bucket in BTC_BUCKETS[1:]},
    }
    return output_rows, metadata


def _float_or_none(value: Any) -> float | None:
    if value is None or value == "":
        return None
    return float(value)


def _fmt_bps(value: Any) -> str:
    numeric = _float_or_none(value)
    return "n/a" if numeric is None else f"{numeric:+.2f} bps"


def _fmt_num(value: Any) -> str:
    numeric = _float_or_none(value)
    return "" if numeric is None else f"{numeric:.6f}"


def _fmt_pct(value: Any) -> str:
    numeric = _float_or_none(value)
    return "n/a" if numeric is None else f"{numeric:.2f}%"


def _fmt_csv(value: Any) -> str | int:
    if isinstance(value, int):
        return value
    numeric = _float_or_none(value)
    return "" if numeric is None else f"{numeric:.6f}"


def write_csv(rows: list[dict[str, Any]]) -> None:
    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    with CSV_PATH.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: _fmt_csv(row[field]) if field not in {"interaction_key", "interaction", "funding_state", "funding_state_label", "btc_bucket", "horizon", "beats_baseline"} else row[field] for field in CSV_FIELDS})


def _eligible_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        row
        for row in rows
        if int(row["sample_count"]) >= MIN_HEADLINE_N and row["mean_return_bps"] is not None
    ]


def select_best(rows: list[dict[str, Any]]) -> dict[str, Any]:
    eligible = _eligible_rows(rows)
    pool = eligible or [row for row in rows if int(row["sample_count"]) > 0 and row["mean_return_bps"] is not None]
    if not pool:
        raise RuntimeError("No populated funding/OI interaction rows")

    def score(row: dict[str, Any]) -> tuple[float, float, float, float, int]:
        mean = float(row["mean_return_bps"] or 0.0)
        excess_random = float(row["excess_vs_random_bps"] or -10_000.0)
        excess_uncond = float(row["excess_vs_unconditional_bps"] or -10_000.0)
        win = float(row["win_rate_pct"] or 0.0)
        beats = 1.0 if row["beats_baseline"] == "YES" else 0.0
        return (beats, excess_random, excess_uncond, mean, int(row["sample_count"]) + int(win))

    return max(pool, key=score)


def classify(best: dict[str, Any]) -> str:
    n = int(best["sample_count"])
    mean = float(best["mean_return_bps"] or 0.0)
    win = float(best["win_rate_pct"] or 0.0)
    beats = best["beats_baseline"] == "YES"
    random_percentile = float(best["random_percentile"] or 0.0)
    if not beats or mean <= 0:
        return "REJECTED"
    if n >= MIN_READY_N and win > 55.0 and random_percentile >= 95.0:
        return "PAPER_SIGNAL_READY"
    if n >= MIN_CANDIDATE_N and win > 55.0 and random_percentile >= 90.0:
        return "PAPER_SIGNAL_CANDIDATE"
    return "WATCH"


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    output = ["| " + " | ".join(headers) + " |"]
    output.append("| " + " | ".join(["---"] + ["---:" for _ in headers[1:]]) + " |")
    for row in rows:
        output.append("| " + " | ".join(str(item) for item in row) + " |")
    return "\n".join(output)


def _top_rows(rows: list[dict[str, Any]], *, limit: int, btc_only: bool = False) -> list[dict[str, Any]]:
    pool = _eligible_rows(rows)
    if btc_only:
        pool = [row for row in pool if row["btc_bucket"] != "ALL"]
    return sorted(
        pool,
        key=lambda row: (
            row["beats_baseline"] == "YES",
            float(row["excess_vs_random_bps"] or -10_000.0),
            float(row["excess_vs_unconditional_bps"] or -10_000.0),
        ),
        reverse=True,
    )[:limit]


def render_report(
    observations: list[Observation],
    rows: list[dict[str, Any]],
    metadata: dict[str, Any],
    aggregate_metadata: dict[str, Any],
    best: dict[str, Any],
    classification: str,
) -> str:
    baseline_stats = aggregate_metadata["baseline_stats"]
    base_rollup = [
        row
        for row in rows
        if row["funding_state"] == "all" and row["btc_bucket"] == "ALL" and row["horizon"] in HORIZONS_MS
    ]
    base_rollup = sorted(base_rollup, key=lambda row: (row["interaction"], row["horizon"]))
    top = _top_rows(rows, limit=12)
    top_btc = _top_rows(rows, limit=12, btc_only=True)
    best_headline = (
        "Best eligible interaction"
        if int(best["sample_count"]) >= MIN_HEADLINE_N
        else f"Best raw interaction (no requested slice reached N >= {MIN_HEADLINE_N})"
    )

    lines = [
        "# Funding + OI Interaction Research",
        "",
        "Scope: research only. No trade signals, strategy changes, risk changes, trading enablement, threshold tuning, or orders were created.",
        "",
        "## Headline",
        "",
        f"- {best_headline}: `{best['interaction']} / {best['funding_state_label']} / {best['btc_bucket']} / {best['horizon']}`.",
        f"- Sample count: `{best['sample_count']}`.",
        f"- Mean return: `{_fmt_bps(best['mean_return_bps'])}`.",
        f"- Win rate: `{_fmt_pct(best['win_rate_pct'])}`.",
        f"- Beats baseline: `{best['beats_baseline']}`.",
        f"- Classification: **{classification}**.",
        "",
        "## Method",
        "",
        "- Observation time: HYPE 5m candle close.",
        "- OI class: current HYPE 5m close delta crossed with latest OI delta versus the previous 5m observation.",
        "- Funding rising/falling: latest stored funding acceleration sign at the observation time.",
        f"- Funding percentile high/low uses existing research thresholds: high >= `{HIGH_PCT:.0f}`, low <= `{LOW_PCT:.0f}`.",
        "- Funding acceleration intensity uses the existing funding-research convention: top/bottom quintile of observed acceleration values.",
        "- Funding sign flip compares the latest funding sample with the immediately prior nonzero-signed sample.",
        "- Forward labels: exact close-to-close HYPE 5m candle matches at 5m, 15m, 1h, and 4h.",
        "- BTC buckets: BULL -> BTC_BULLISH, BEAR -> BTC_BEARISH, MIXED/UNKNOWN -> BTC_CHOP.",
        "- Controls: every row compares against unconditional horizon drift and a 10,000-draw random timestamp baseline with the same sample size.",
        "",
        "## Data Window",
        "",
        f"- Observations: `{len(observations)}`.",
        f"- Observation window: `{_iso_ms(metadata['first_observation_ms'])}` -> `{_iso_ms(metadata['last_observation_ms'])}`.",
        f"- Latest HYPE 5m candle: `{_iso_ms(metadata['latest_hype_5m_ms'])}`.",
        f"- Latest OI: `{_iso_ms(metadata['latest_oi_ms'])}`.",
        f"- Latest funding: `{_iso_ms(metadata['latest_funding_ms'])}`.",
        f"- Latest local BTC regime candle: `{_iso_ms(metadata['latest_btc_context_ms'])}`.",
        f"- Skipped rows without previous candle: `{metadata['skipped_no_previous_candle']}`.",
        f"- Skipped rows without OI: `{metadata['skipped_no_oi']}`.",
        f"- Skipped rows without previous OI: `{metadata['skipped_no_previous_oi']}`.",
        f"- Acceleration top quintile threshold: `{aggregate_metadata['accel_hi']}`.",
        f"- Acceleration bottom quintile threshold: `{aggregate_metadata['accel_lo']}`.",
        "",
        "BTC caveat: the local BTC regime context is older than the latest HYPE/OI/funding rows, so BTC interaction rows are useful for shadow research but not promotion.",
        "",
        "## Unconditional Baselines",
        "",
        _table(
            ["Horizon", "N", "Mean", "Median", "Win rate"],
            [
                [
                    horizon,
                    baseline_stats[horizon]["n"],
                    _fmt_bps(baseline_stats[horizon]["mean"]),
                    _fmt_bps(baseline_stats[horizon]["median"]),
                    _fmt_pct(baseline_stats[horizon]["win"]),
                ]
                for horizon in HORIZONS_MS
            ],
        ),
        "",
        "## Base Requested Interactions",
        "",
        _table(
            ["Interaction", "Horizon", "N", "Mean", "Median", "Win", "Excess", "Random excess", "Beats"],
            [
                [
                    row["interaction"],
                    row["horizon"],
                    row["sample_count"],
                    _fmt_bps(row["mean_return_bps"]),
                    _fmt_bps(row["median_return_bps"]),
                    _fmt_pct(row["win_rate_pct"]),
                    _fmt_bps(row["excess_vs_unconditional_bps"]),
                    _fmt_bps(row["excess_vs_random_bps"]),
                    row["beats_baseline"],
                ]
                for row in base_rollup
            ],
        ),
        "",
        "## Strongest Funding State Overlays",
        "",
        _table(
            ["Interaction", "Funding state", "BTC", "Horizon", "N", "Mean", "Win", "Excess", "Random excess", "Pctl"],
            [
                [
                    row["interaction"],
                    row["funding_state_label"],
                    row["btc_bucket"],
                    row["horizon"],
                    row["sample_count"],
                    _fmt_bps(row["mean_return_bps"]),
                    _fmt_pct(row["win_rate_pct"]),
                    _fmt_bps(row["excess_vs_unconditional_bps"]),
                    _fmt_bps(row["excess_vs_random_bps"]),
                    _fmt_pct(row["random_percentile"]),
                ]
                for row in top
            ],
        ),
        "",
        "## BTC Regime Interactions",
        "",
        _table(
            ["Interaction", "Funding state", "BTC", "Horizon", "N", "Mean", "Win", "Excess", "Random excess", "Pctl"],
            [
                [
                    row["interaction"],
                    row["funding_state_label"],
                    row["btc_bucket"],
                    row["horizon"],
                    row["sample_count"],
                    _fmt_bps(row["mean_return_bps"]),
                    _fmt_pct(row["win_rate_pct"]),
                    _fmt_bps(row["excess_vs_unconditional_bps"]),
                    _fmt_bps(row["excess_vs_random_bps"]),
                    _fmt_pct(row["random_percentile"]),
                ]
                for row in top_btc
            ],
        ),
        "",
        "## Classification Rules",
        "",
        "- REJECTED: no eligible interaction has positive mean and beats both unconditional and random baselines.",
        "- WATCH: interaction is positive or interesting but underpowered, regime-stale, or fails promotion gates.",
        "- PAPER_SIGNAL_CANDIDATE: N >= 30, positive mean, win rate > 55%, beats both baselines, and random percentile >= 90.",
        "- PAPER_SIGNAL_READY: N >= 100 with the same gates and random percentile >= 95. BTC context must be fresh before promotion.",
        "",
        f"Current classification: **{classification}**",
        "",
        "## Artifacts",
        "",
        f"- Aggregate CSV: `{CSV_PATH.as_posix()}`.",
        f"- Validation log: `{LOG_PATH.as_posix()}`.",
        "",
    ]
    return "\n".join(lines)


def write_report(
    observations: list[Observation],
    rows: list[dict[str, Any]],
    metadata: dict[str, Any],
    aggregate_metadata: dict[str, Any],
    best: dict[str, Any],
    classification: str,
) -> None:
    DOC_PATH.parent.mkdir(parents=True, exist_ok=True)
    DOC_PATH.write_text(
        render_report(observations, rows, metadata, aggregate_metadata, best, classification),
        encoding="utf-8",
    )


def write_log(
    observations: list[Observation],
    rows: list[dict[str, Any]],
    metadata: dict[str, Any],
    aggregate_metadata: dict[str, Any],
    best: dict[str, Any],
    classification: str,
) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    best_headline = (
        "Best eligible interaction"
        if int(best["sample_count"]) >= MIN_HEADLINE_N
        else f"Best raw interaction; no requested slice reached N >= {MIN_HEADLINE_N}"
    )
    lines = [
        "Funding + OI interaction validation",
        f"Generated at UTC: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        "",
        "Scope guard:",
        "- Research-only offline analysis from local DB.",
        "- No strategy code changed.",
        "- No trade signals created.",
        "- No risk settings changed.",
        "- Trading not enabled and no orders placed.",
        "- No thresholds tuned; existing research thresholds reused.",
        "",
        f"- observations={len(observations)}",
        f"- aggregate_rows={len(rows)}",
        f"- observation_window={_iso_ms(metadata['first_observation_ms'])} to {_iso_ms(metadata['last_observation_ms'])}",
        f"- latest_hype_5m={_iso_ms(metadata['latest_hype_5m_ms'])}",
        f"- latest_oi={_iso_ms(metadata['latest_oi_ms'])}",
        f"- latest_funding={_iso_ms(metadata['latest_funding_ms'])}",
        f"- latest_btc_context={_iso_ms(metadata['latest_btc_context_ms'])}",
        f"- class_counts={aggregate_metadata['class_counts']}",
        f"- funding_direction_counts={aggregate_metadata['funding_direction_counts']}",
        f"- btc_bucket_counts={aggregate_metadata['btc_bucket_counts']}",
        f"- accel_hi={aggregate_metadata['accel_hi']}",
        f"- accel_lo={aggregate_metadata['accel_lo']}",
        "",
        f"{best_headline}:",
        f"- interaction={best['interaction']}",
        f"- funding_state={best['funding_state_label']}",
        f"- btc_bucket={best['btc_bucket']}",
        f"- horizon={best['horizon']}",
        f"- sample_count={best['sample_count']}",
        f"- mean_return_bps={_fmt_bps(best['mean_return_bps'])}",
        f"- median_return_bps={_fmt_bps(best['median_return_bps'])}",
        f"- win_rate={_fmt_pct(best['win_rate_pct'])}",
        f"- excess_vs_unconditional={_fmt_bps(best['excess_vs_unconditional_bps'])}",
        f"- excess_vs_random={_fmt_bps(best['excess_vs_random_bps'])}",
        f"- random_percentile={_fmt_pct(best['random_percentile'])}",
        f"- beats_baseline={best['beats_baseline']}",
        f"- classification={classification}",
        "",
        "Artifacts:",
        f"- doc={DOC_PATH.as_posix()}",
        f"- csv={CSV_PATH.as_posix()}",
        f"- log={LOG_PATH.as_posix()}",
    ]
    LOG_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def next_step(classification: str, best: dict[str, Any]) -> str:
    if classification in {"PAPER_SIGNAL_CANDIDATE", "PAPER_SIGNAL_READY"}:
        return "Refresh BTC regime data, then run a separated OOS shadow validation for this exact interaction without changing strategy or risk."
    if classification == "WATCH":
        return "Refresh BTC regime data and continue read-only collection until this exact interaction has at least 30 fresh OOS samples."
    return "Do not promote; refresh BTC regime data and rerun funding/OI interaction research after additional read-only collection."


def main() -> int:
    observations, metadata = build_observations()
    rows, aggregate_metadata = aggregate(observations)
    best = select_best(rows)
    final_classification = classify(best)

    write_csv(rows)
    write_report(observations, rows, metadata, aggregate_metadata, best, final_classification)
    write_log(observations, rows, metadata, aggregate_metadata, best, final_classification)

    best_label = f"{best['interaction']} / {best['funding_state_label']} / {best['btc_bucket']}"
    if int(best["sample_count"]) < MIN_HEADLINE_N:
        best_label += " (raw underpowered)"

    print(
        json.dumps(
            {
                "best_interaction": best_label,
                "sample_count": int(best["sample_count"]),
                "best_horizon": best["horizon"],
                "mean_return": _fmt_bps(best["mean_return_bps"]),
                "win_rate": _fmt_pct(best["win_rate_pct"]),
                "beats_baseline": best["beats_baseline"],
                "classification": final_classification,
                "next_exact_step": next_step(final_classification, best),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
