from __future__ import annotations

import csv
import json
import math
import random
import statistics
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from src.data.store import Store
from src.indicators.cross_asset import build_cross_asset_context
from src.research.oi_divergence import FIVE_MIN_MS, _FundingLookup, _PointLookup, _asset_regime, classify_oi_divergence

DB_PATH = Path("data/hype.db")
CSV_PATH = Path("data/research/oi_divergence_oos.csv")
TRACKER_PATH = Path("docs/OI_DIVERGENCE_OOS_TRACKER.md")
LOG_PATH = Path("logs/oi_divergence_oos_validation.txt")

PREVIOUS_WINDOW_END_UTC = "2026-05-31T23:45:00+00:00"
PREVIOUS_WINDOW_END_MS = int(datetime.fromisoformat(PREVIOUS_WINDOW_END_UTC).timestamp() * 1000)
HORIZON_MS = 60 * 60 * 1000
TARGET_CLASS = "price_down_oi_down"
RANDOM_SEED = 20260602
RANDOM_DRAWS = 10_000

CSV_FIELDS = [
    "timestamp_ms",
    "timestamp_utc",
    "price",
    "open_interest",
    "oi_timestamp_ms",
    "oi_timestamp_utc",
    "oi_delta",
    "funding",
    "funding_timestamp_ms",
    "funding_timestamp_utc",
    "funding_percentile",
    "funding_acceleration",
    "btc_regime",
    "eth_regime",
    "classification",
    "forward_return_1h",
    "forward_return_1h_bps",
    "is_target_setup",
    "is_funding_percentile_high",
    "is_btc_bearish",
    "is_target_funding_high_btc_bearish",
]

CLASS_LABELS = {
    "price_up_oi_up": "price up / OI up",
    "price_up_oi_down": "price up / OI down",
    "price_down_oi_up": "price down / OI up",
    "price_down_oi_down": "price down / OI down",
    "flat_or_zero_delta": "flat or zero delta",
}


def iso_ms(ts_ms: int | None) -> str:
    if ts_ms is None:
        return ""
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).isoformat()


def load_existing() -> list[dict[str, Any]]:
    if not CSV_PATH.exists():
        return []
    with CSV_PATH.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write_csv(rows: list[dict[str, Any]]) -> None:
    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda row: int(row["timestamp_ms"]))
    with CSV_PATH.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).lower() == "true"


def row_return_bps(row: dict[str, Any]) -> float:
    return float(row["forward_return_1h_bps"])


def stats(values: list[float]) -> dict[str, Any]:
    vals = [value for value in values if value is not None]
    if not vals:
        return {"n": 0, "mean": None, "median": None, "win": None, "worst": None, "best": None, "std": None}
    return {
        "n": len(vals),
        "mean": sum(vals) / len(vals),
        "median": statistics.median(vals),
        "win": sum(1 for value in vals if value > 0) / len(vals),
        "worst": min(vals),
        "best": max(vals),
        "std": statistics.stdev(vals) if len(vals) > 1 else 0.0,
    }


def trimmed_mean(values: list[float]) -> float | None:
    vals = sorted(values)
    if len(vals) <= 10:
        return None
    trimmed = vals[5:-5]
    return sum(trimmed) / len(trimmed) if trimmed else None


def format_bps(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f} bps"


def format_num(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def format_pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2%}"


def md_table(headers: list[str], rows: list[list[Any]]) -> str:
    output = ["| " + " | ".join(headers) + " |"]
    output.append("| " + " | ".join(["---"] + ["---:" for _ in headers[1:]]) + " |")
    for row in rows:
        output.append("| " + " | ".join(str(item) for item in row) + " |")
    return "\n".join(output)


def stat_row(label: str, values: list[float]) -> list[Any]:
    s = stats(values)
    return [
        label,
        s["n"],
        format_num(s["mean"]),
        format_num(s["median"]),
        format_pct(s["win"]),
        format_num(s["worst"]),
        format_num(s["best"]),
        format_num(s["std"]),
    ]


def build_oos_rows(existing_timestamps: set[int]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    with Store(DB_PATH, migrate=False) as store:
        candles = sorted(store.query_candles("HYPE", "5m", 0, 10**18), key=lambda candle: candle.open_ts_ms)
        oi_points = store.read_open_interest("HYPE", 0, 10**18)
        funding_points = store.read_funding("HYPE", 0, 10**18)
        btc_candles = [
            *store.query_candles("BTC", "1h", 0, 10**18),
            *store.query_candles("BTC", "4h", 0, 10**18),
        ]
        eth_candles = [
            *store.query_candles("ETH", "1h", 0, 10**18),
            *store.query_candles("ETH", "4h", 0, 10**18),
        ]

    candle_by_open = {candle.open_ts_ms: candle for candle in candles}
    cross_asset = build_cross_asset_context(
        [{"ts_ms": candle.open_ts_ms + FIVE_MIN_MS} for candle in candles],
        btc_candles=btc_candles,
        eth_candles=eth_candles,
    )
    candle_index = {candle.open_ts_ms: index for index, candle in enumerate(candles)}
    oi_lookup = _PointLookup(sorted(oi_points, key=lambda point: point.ts_ms))
    funding_lookup = _FundingLookup(sorted(funding_points, key=lambda point: point.ts_ms))

    new_rows: list[dict[str, Any]] = []
    skipped_gap_rows = 0
    skipped_missing_future = 0
    latest_btc_context_ms = max((candle.open_ts_ms for candle in btc_candles), default=None)

    for candle in candles:
        timestamp_ms = candle.open_ts_ms + FIVE_MIN_MS
        if timestamp_ms <= PREVIOUS_WINDOW_END_MS:
            continue
        if timestamp_ms in existing_timestamps:
            continue

        previous_candle = candle_by_open.get(candle.open_ts_ms - FIVE_MIN_MS)
        if previous_candle is None:
            skipped_gap_rows += 1
            continue
        future_candle = candle_by_open.get(candle.open_ts_ms + HORIZON_MS)
        if future_candle is None:
            skipped_missing_future += 1
            continue

        oi = oi_lookup.latest_at(timestamp_ms)
        previous_oi = oi_lookup.latest_at(previous_candle.open_ts_ms + FIVE_MIN_MS)
        if oi is None or previous_oi is None:
            continue

        funding = funding_lookup.latest_at(timestamp_ms)
        funding_analytics = funding_lookup.analytics_at(timestamp_ms)
        funding_percentile = funding_analytics["percentile"]
        oi_delta = oi.oi - previous_oi.oi
        classification = classify_oi_divergence(candle.c - previous_candle.c, oi_delta)
        forward_return = float((future_candle.c / candle.c) - Decimal("1")) if candle.c > 0 else 0.0
        index = candle_index[candle.open_ts_ms]
        btc_regime = _asset_regime(cross_asset["btc_1h_trend_up"][index], cross_asset["btc_4h_trend_up"][index])
        eth_regime = _asset_regime(cross_asset["eth_1h_trend_up"][index], cross_asset["eth_4h_trend_up"][index])
        is_target = classification == TARGET_CLASS
        is_funding_high = funding_percentile is not None and float(funding_percentile) >= 75.0
        is_btc_bearish = btc_regime == "BEAR"

        new_rows.append(
            {
                "timestamp_ms": timestamp_ms,
                "timestamp_utc": iso_ms(timestamp_ms),
                "price": str(candle.c),
                "open_interest": str(oi.oi),
                "oi_timestamp_ms": oi.ts_ms,
                "oi_timestamp_utc": iso_ms(oi.ts_ms),
                "oi_delta": str(oi_delta),
                "funding": "" if funding is None else str(funding.rate),
                "funding_timestamp_ms": "" if funding is None else funding.ts_ms,
                "funding_timestamp_utc": "" if funding is None else iso_ms(funding.ts_ms),
                "funding_percentile": "" if funding_percentile is None else funding_percentile,
                "funding_acceleration": ""
                if funding_analytics["acceleration"] is None
                else str(funding_analytics["acceleration"]),
                "btc_regime": btc_regime,
                "eth_regime": eth_regime,
                "classification": classification,
                "forward_return_1h": forward_return,
                "forward_return_1h_bps": forward_return * 10_000,
                "is_target_setup": is_target,
                "is_funding_percentile_high": is_funding_high,
                "is_btc_bearish": is_btc_bearish,
                "is_target_funding_high_btc_bearish": is_target and is_funding_high and is_btc_bearish,
            }
        )

    metadata = {
        "skipped_gap_rows": skipped_gap_rows,
        "skipped_missing_future_rows": skipped_missing_future,
        "latest_hype_5m_open_ms": max((candle.open_ts_ms for candle in candles), default=None),
        "latest_btc_context_ms": latest_btc_context_ms,
    }
    return new_rows, metadata


def random_baseline(all_values: list[float], sample_size: int) -> tuple[dict[str, Any], float | None]:
    if sample_size <= 0 or len(all_values) < sample_size:
        return stats([]), None
    rng = random.Random(RANDOM_SEED)
    means = []
    for _ in range(RANDOM_DRAWS):
        sample = rng.sample(all_values, sample_size)
        means.append(sum(sample) / len(sample))
    return stats(means), None


def main() -> int:
    existing_rows = load_existing()
    existing_timestamps = {int(row["timestamp_ms"]) for row in existing_rows}
    new_rows, metadata = build_oos_rows(existing_timestamps)
    all_rows = sorted([*existing_rows, *new_rows], key=lambda row: int(row["timestamp_ms"]))
    write_csv(all_rows)

    all_values = [row_return_bps(row) for row in all_rows]
    target_rows = [row for row in all_rows if truthy(row["is_target_setup"])]
    target_values = [row_return_bps(row) for row in target_rows]
    funding_high_rows = [row for row in target_rows if truthy(row["is_funding_percentile_high"])]
    btc_bear_rows = [row for row in target_rows if truthy(row["is_btc_bearish"])]
    combo_rows = [row for row in target_rows if truthy(row["is_target_funding_high_btc_bearish"])]

    target_stats = stats(target_values)
    uncond_stats = stats(all_values)
    outlier_removed_mean = trimmed_mean(target_values)
    random_stats, _ = random_baseline(all_values, target_stats["n"])
    target_vs_uncond = None if target_stats["mean"] is None or uncond_stats["mean"] is None else target_stats["mean"] - uncond_stats["mean"]
    target_vs_random = None if target_stats["mean"] is None or random_stats["mean"] is None else target_stats["mean"] - random_stats["mean"]
    random_percentile = None
    if target_stats["n"] > 0 and len(all_values) >= target_stats["n"] and target_stats["mean"] is not None:
        rng = random.Random(RANDOM_SEED)
        means = [sum(sample := rng.sample(all_values, target_stats["n"])) / len(sample) for _ in range(RANDOM_DRAWS)]
        random_percentile = sum(1 for mean in means if mean <= target_stats["mean"]) / len(means)
        random_stats = stats(means)
        target_vs_random = target_stats["mean"] - random_stats["mean"]

    edge_survives_outliers = outlier_removed_mean is not None and outlier_removed_mean > 0
    beats_unconditional = target_vs_uncond is not None and target_vs_uncond > 0
    beats_random = target_vs_random is not None and target_vs_random > 0
    if target_stats["n"] < 30:
        classification = "WATCH_ONLY"
    elif target_stats["n"] >= 100 and beats_unconditional and beats_random:
        classification = "PAPER_SIGNAL_READY"
    elif target_stats["n"] >= 30 and edge_survives_outliers:
        classification = "PAPER_SIGNAL_CANDIDATE"
    else:
        classification = "WATCH_ONLY"

    class_counts = Counter(row["classification"] for row in all_rows)
    btc_counts = Counter(row["btc_regime"] for row in all_rows)
    first_ts = all_rows[0]["timestamp_utc"] if all_rows else "n/a"
    last_ts = all_rows[-1]["timestamp_utc"] if all_rows else "n/a"
    latest_oi_ts = max((row["oi_timestamp_utc"] for row in all_rows if row.get("oi_timestamp_utc")), default="n/a")
    latest_funding_ts = max((row["funding_timestamp_utc"] for row in all_rows if row.get("funding_timestamp_utc")), default="n/a")

    tracker_lines = [
        "# OI Divergence OOS Tracker",
        "",
        "Scope: shadow validation only. No trade signals, strategy changes, risk changes, trading enablement, threshold tuning, or orders were created.",
        "",
        "## Target Setup",
        "",
        "- Class: `price down / OI down`",
        "- Horizon: `1h` forward return",
        "- Key interaction to watch: `funding percentile high + BTC bearish`",
        "- In-sample data remains separate in `data/research/oi_divergence_observations.csv`.",
        "- OOS tracker data lives in `data/research/oi_divergence_oos.csv`.",
        "",
        "## Append Status",
        "",
        f"- New rows added this update: `{len(new_rows)}`",
        "- Rows are added only when the prior 5m candle and exact 1h future candle are both present.",
        f"- Skipped rows at collection gaps: `{metadata['skipped_gap_rows']}`",
        f"- Skipped rows without exact 1h future candle: `{metadata['skipped_missing_future_rows']}`",
        f"- Latest OI timestamp available in OOS rows: `{latest_oi_ts}`",
        f"- Latest funding timestamp available in OOS rows: `{latest_funding_ts}`",
        f"- Current OOS window: `{first_ts}` to `{last_ts}`",
        f"- Latest local BTC/ETH regime context candle: `{iso_ms(metadata['latest_btc_context_ms'])}`",
        "",
        "## OOS Sample",
        "",
        f"- Total OOS rows: `{len(all_rows)}`",
        f"- Target setup rows: `{target_stats['n']}`",
        f"- Target + BTC bearish rows: `{len(btc_bear_rows)}`",
        f"- Target + funding percentile high rows: `{len(funding_high_rows)}`",
        f"- Target + funding percentile high + BTC bearish rows: `{len(combo_rows)}`",
        f"- Class counts: `{dict(class_counts)}`",
        f"- BTC regime counts: `{dict(btc_counts)}`",
        "",
        "## Performance",
        "",
        md_table(
            ["Slice", "N", "Mean bps", "Median bps", "Win rate", "Worst bps", "Best bps", "Std bps"],
            [
                stat_row("all OOS timestamps", all_values),
                stat_row("target: price down / OI down", target_values),
                stat_row("target + BTC bearish", [row_return_bps(row) for row in btc_bear_rows]),
                stat_row("target + funding percentile high", [row_return_bps(row) for row in funding_high_rows]),
                stat_row("target + funding high + BTC bearish", [row_return_bps(row) for row in combo_rows]),
                [
                    "random timestamp baseline means",
                    random_stats["n"],
                    format_num(random_stats["mean"]),
                    format_num(random_stats["median"]),
                    format_pct(random_stats["win"]),
                    format_num(random_stats["worst"]),
                    format_num(random_stats["best"]),
                    format_num(random_stats["std"]),
                ],
            ],
        ),
        "",
        "## Baseline Comparisons",
        "",
        f"- Target mean: `{format_bps(target_stats['mean'])}`",
        f"- Unconditional OOS mean: `{format_bps(uncond_stats['mean'])}`",
        f"- Target minus unconditional: `{format_bps(target_vs_uncond)}`",
        f"- Random timestamp baseline mean: `{format_bps(random_stats['mean'])}`",
        f"- Target minus random timestamp baseline: `{format_bps(target_vs_random)}`",
        f"- Random baseline percentile of target mean: `{format_pct(random_percentile)}`",
        f"- Outlier-removed mean: `{format_bps(outlier_removed_mean)}`",
        f"- Edge survives outliers: `{'YES' if edge_survives_outliers else 'NO'}`",
        f"- Beats unconditional baseline: `{'YES' if beats_unconditional else 'NO'}`",
        f"- Beats random baseline: `{'YES' if beats_random else 'NO'}`",
        "",
        "## Classification",
        "",
        "- `N < 30`: `WATCH_ONLY`",
        "- `N >= 30` and edge survives outliers: `PAPER_SIGNAL_CANDIDATE`",
        "- `N >= 100` and beats baseline/OOS: `PAPER_SIGNAL_READY`",
        "",
        f"Current classification: **{classification}**",
        "",
        "## Next Exact Step",
        "",
        (
            "Continue read-only collection until the target setup reaches at least 30 OOS samples, then rerun this validation with outlier removal."
            if classification == "WATCH_ONLY"
            else "Design a paper-only shadow candidate review without changing strategy, risk, or trading state."
        ),
        "",
    ]
    TRACKER_PATH.write_text("\n".join(tracker_lines), encoding="utf-8")

    log_lines = [
        "OI divergence OOS validation",
        f"Generated at UTC: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        "",
        "Scope guard:",
        "- Research-only OOS validation from local data.",
        "- No strategy code changed.",
        "- No trade signals created.",
        "- No risk settings changed.",
        "- Trading not enabled and no orders placed.",
        "- No thresholds tuned.",
        "",
        f"- previous_window_end_utc={PREVIOUS_WINDOW_END_UTC}",
        "- horizon=1h",
        f"- new_oos_rows_added={len(new_rows)}",
        f"- total_oos_rows={len(all_rows)}",
        f"- target_sample_count={target_stats['n']}",
        f"- target_mean_bps={format_num(target_stats['mean'])}",
        f"- target_median_bps={format_num(target_stats['median'])}",
        f"- target_win_rate={format_pct(target_stats['win'])}",
        f"- target_worst_bps={format_num(target_stats['worst'])}",
        f"- target_best_bps={format_num(target_stats['best'])}",
        f"- target_std_bps={format_num(target_stats['std'])}",
        f"- outlier_removed_mean_bps={format_num(outlier_removed_mean)}",
        f"- unconditional_mean_bps={format_num(uncond_stats['mean'])}",
        f"- target_minus_unconditional_bps={format_num(target_vs_uncond)}",
        f"- random_baseline_mean_bps={format_num(random_stats['mean'])}",
        f"- target_minus_random_baseline_bps={format_num(target_vs_random)}",
        f"- random_baseline_percentile={format_pct(random_percentile)}",
        f"- target_funding_high_count={len(funding_high_rows)}",
        f"- target_btc_bearish_count={len(btc_bear_rows)}",
        f"- target_funding_high_btc_bearish_count={len(combo_rows)}",
        f"- edge_survives_outliers={'YES' if edge_survives_outliers else 'NO'}",
        f"- classification={classification}",
        f"- class_counts={dict(class_counts)}",
        f"- btc_regime_counts={dict(btc_counts)}",
        f"- skipped_gap_rows={metadata['skipped_gap_rows']}",
        f"- skipped_missing_future_rows={metadata['skipped_missing_future_rows']}",
        f"- latest_btc_context={iso_ms(metadata['latest_btc_context_ms'])}",
        "",
        "Artifacts:",
        f"- tracker={TRACKER_PATH.as_posix()}",
        f"- csv={CSV_PATH.as_posix()}",
        f"- validation_log={LOG_PATH.as_posix()}",
    ]
    LOG_PATH.write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    next_step = (
        "Continue read-only collection until the target setup reaches at least 30 OOS samples, then rerun this validation with outlier removal."
        if classification == "WATCH_ONLY"
        else "Design a paper-only shadow candidate review without changing strategy, risk, or trading state."
    )
    print(
        json.dumps(
            {
                "new_oos_rows_added": len(new_rows),
                "total_oos_sample_count": len(all_rows),
                "target_setup_sample_count": target_stats["n"],
                "mean_return_bps": format_bps(target_stats["mean"]),
                "win_rate": format_pct(target_stats["win"]),
                "baseline_comparison": f"{format_bps(target_vs_uncond)} vs unconditional; {format_bps(target_vs_random)} vs random",
                "classification": classification,
                "next_exact_step": next_step,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
