"""Offline OI divergence research for HYPE.

This module builds point-in-time observations from persisted candles, open
interest, funding, and BTC/ETH context. It is research-only: it does not create
trade signals, mutate strategy/risk settings, or place orders.
"""
from __future__ import annotations

import csv
from bisect import bisect_left
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

from ..data.funding_analytics import (
    DEFAULT_FUNDING_ACCELERATION_LOOKBACK_POINTS,
    DEFAULT_FUNDING_PERCENTILE_LOOKBACK_POINTS,
)
from ..data.store import DEFAULT_DB_PATH, OIPoint, Store
from ..exchange.market_data import Candle, FundingPoint
from ..indicators.cross_asset import build_cross_asset_context

FIVE_MIN_MS = 5 * 60 * 1000
ONE_HOUR_MS = 60 * 60 * 1000
FOUR_HOUR_MS = 4 * ONE_HOUR_MS
MAX_SQLITE_INT = 9_223_372_036_854_775_807

HORIZON_BARS = {
    "5m": 1,
    "15m": 3,
    "1h": 12,
    "4h": 48,
}

DIVERGENCE_CLASSES = (
    "price_up_oi_up",
    "price_up_oi_down",
    "price_down_oi_up",
    "price_down_oi_down",
)

HUMAN_CLASS_LABELS = {
    "price_up_oi_up": "price up / OI up",
    "price_up_oi_down": "price up / OI down",
    "price_down_oi_up": "price down / OI up",
    "price_down_oi_down": "price down / OI down",
    "flat_or_zero_delta": "flat or zero delta",
}

CSV_FIELDS = (
    "timestamp_ms",
    "timestamp_utc",
    "price",
    "open_interest",
    "oi_delta",
    "funding",
    "funding_percentile",
    "funding_acceleration",
    "btc_regime",
    "eth_regime",
    "classification",
    "forward_return_5m",
    "forward_return_15m",
    "forward_return_1h",
    "forward_return_4h",
)


class OIDivergenceResearchError(RuntimeError):
    """Raised when OI divergence research cannot be produced from local data."""


@dataclass(frozen=True)
class OIDivergenceObservation:
    """One labeled, point-in-time OI divergence observation."""

    timestamp_ms: int
    price: Decimal
    open_interest: Decimal
    oi_delta: Decimal
    funding: Decimal | None
    funding_percentile: float | None
    funding_acceleration: Decimal | None
    btc_regime: str
    eth_regime: str
    classification: str
    forward_returns: dict[str, float]


@dataclass(frozen=True)
class GroupStats:
    """Conditional forward-return stats for one grouping key."""

    key: str
    count: int
    mean_returns: dict[str, float]
    median_returns: dict[str, float]
    win_rates: dict[str, float]


@dataclass(frozen=True)
class OIDivergenceResearchResult:
    """Complete OI divergence research output."""

    asset: str
    observations: list[OIDivergenceObservation]
    conditional_returns: list[GroupStats]
    strongest_combinations: list[GroupStats]
    weakest_combinations: list[GroupStats]
    edge_evidence: bool
    edge_detail: str
    start_ms: int | None
    end_ms: int | None
    min_combo_samples: int

    @property
    def sample_count(self) -> int:
        """Total labeled observation rows."""

        return len(self.observations)

    @property
    def classified_sample_count(self) -> int:
        """Rows assigned to one of the four requested OI divergence classes."""

        return sum(1 for row in self.observations if row.classification in DIVERGENCE_CLASSES)

    @property
    def unclassified_sample_count(self) -> int:
        """Rows with flat price or flat OI delta."""

        return self.sample_count - self.classified_sample_count


def run_oi_divergence_research(
    db_path: Path | str = DEFAULT_DB_PATH,
    *,
    asset: str = "HYPE",
    start_ms: int = 0,
    end_ms: int = MAX_SQLITE_INT,
    min_combo_samples: int = 20,
) -> OIDivergenceResearchResult:
    """Load persisted data and produce an offline OI divergence research result."""

    with Store(Path(db_path), migrate=False) as store:
        candles = _load_candles_for_labels(store, asset, start_ms, end_ms)
        if not candles:
            raise OIDivergenceResearchError(f"No {asset} 5m candles found in {db_path}")

        load_end_ms = _safe_label_end_ms(end_ms)
        oi_points = store.read_open_interest(asset, 0, load_end_ms)
        funding_points = store.read_funding(asset, 0, load_end_ms)
        btc_candles = [
            *store.query_candles("BTC", "1h", 0, load_end_ms),
            *store.query_candles("BTC", "4h", 0, load_end_ms),
        ]
        eth_candles = [
            *store.query_candles("ETH", "1h", 0, load_end_ms),
            *store.query_candles("ETH", "4h", 0, load_end_ms),
        ]

    observations = build_observations(
        candles,
        oi_points,
        funding_points,
        btc_candles=btc_candles,
        eth_candles=eth_candles,
        start_ms=start_ms,
        end_ms=end_ms,
    )
    return summarize_observations(
        observations,
        asset=asset,
        min_combo_samples=min_combo_samples,
    )


def build_observations(
    candles: list[Candle],
    oi_points: list[OIPoint],
    funding_points: list[FundingPoint],
    *,
    btc_candles: list[Candle] | None = None,
    eth_candles: list[Candle] | None = None,
    start_ms: int = 0,
    end_ms: int = MAX_SQLITE_INT,
) -> list[OIDivergenceObservation]:
    """Build fully labeled observations from in-memory data.

    Observation time is the close of each HYPE 5m candle. The current candle
    close, latest OI/funding at or before that close, and the latest completed
    BTC/ETH 1h/4h candles are used. Forward labels require all requested
    horizons to be available; trailing rows without 4h labels are skipped.
    """

    ordered_candles = sorted(candles, key=lambda candle: candle.open_ts_ms)
    if len(ordered_candles) <= max(HORIZON_BARS.values()):
        return []

    observation_rows = [{"ts_ms": candle.open_ts_ms + FIVE_MIN_MS} for candle in ordered_candles]
    cross_asset = build_cross_asset_context(
        observation_rows,
        btc_candles=btc_candles or [],
        eth_candles=eth_candles or [],
    )
    oi_series = _PointLookup(sorted(oi_points, key=lambda point: point.ts_ms))
    funding_series = _FundingLookup(sorted(funding_points, key=lambda point: point.ts_ms))

    observations: list[OIDivergenceObservation] = []
    latest_oi_by_index: dict[int, OIPoint] = {}

    for index, candle in enumerate(ordered_candles):
        timestamp_ms = candle.open_ts_ms + FIVE_MIN_MS
        oi = oi_series.latest_at(timestamp_ms)
        if oi is not None:
            latest_oi_by_index[index] = oi

        if timestamp_ms < start_ms or timestamp_ms > end_ms:
            continue
        if index == 0 or index + max(HORIZON_BARS.values()) >= len(ordered_candles):
            continue
        if oi is None:
            continue

        previous_oi = _previous_observation_oi(latest_oi_by_index, index)
        if previous_oi is None:
            continue

        previous_price = ordered_candles[index - 1].c
        price_delta = candle.c - previous_price
        oi_delta = oi.oi - previous_oi.oi
        funding = funding_series.latest_at(timestamp_ms)
        funding_analytics = funding_series.analytics_at(timestamp_ms)
        btc_regime = _asset_regime(
            cross_asset["btc_1h_trend_up"][index],
            cross_asset["btc_4h_trend_up"][index],
        )
        eth_regime = _asset_regime(
            cross_asset["eth_1h_trend_up"][index],
            cross_asset["eth_4h_trend_up"][index],
        )
        forward_returns = {
            horizon: _forward_return(candle.c, ordered_candles[index + bars].c)
            for horizon, bars in HORIZON_BARS.items()
        }
        observations.append(
            OIDivergenceObservation(
                timestamp_ms=timestamp_ms,
                price=candle.c,
                open_interest=oi.oi,
                oi_delta=oi_delta,
                funding=None if funding is None else funding.rate,
                funding_percentile=funding_analytics["percentile"],
                funding_acceleration=funding_analytics["acceleration"],
                btc_regime=btc_regime,
                eth_regime=eth_regime,
                classification=classify_oi_divergence(price_delta, oi_delta),
                forward_returns=forward_returns,
            )
        )

    return observations


def summarize_observations(
    observations: list[OIDivergenceObservation],
    *,
    asset: str = "HYPE",
    min_combo_samples: int = 20,
) -> OIDivergenceResearchResult:
    """Summarize observations into conditional returns and ranked combinations."""

    conditional_returns = [
        _group_stats(label, [row for row in observations if row.classification == label])
        for label in DIVERGENCE_CLASSES
    ]
    conditional_returns = [stats for stats in conditional_returns if stats.count > 0]

    combo_groups: dict[str, list[OIDivergenceObservation]] = {}
    for row in observations:
        if row.classification not in DIVERGENCE_CLASSES:
            continue
        class_label = HUMAN_CLASS_LABELS.get(row.classification, row.classification)
        key = f"{class_label} / BTC {row.btc_regime} / ETH {row.eth_regime}"
        combo_groups.setdefault(key, []).append(row)

    combo_stats = [
        _group_stats(key, rows)
        for key, rows in combo_groups.items()
        if len(rows) >= min_combo_samples
    ]
    combo_stats.sort(key=lambda stats: stats.mean_returns["1h"], reverse=True)

    edge_evidence, edge_detail = _edge_evidence(conditional_returns)
    result_start = min((row.timestamp_ms for row in observations), default=None)
    result_end = max((row.timestamp_ms for row in observations), default=None)
    return OIDivergenceResearchResult(
        asset=asset,
        observations=observations,
        conditional_returns=conditional_returns,
        strongest_combinations=combo_stats[:5],
        weakest_combinations=list(reversed(combo_stats[-5:])),
        edge_evidence=edge_evidence,
        edge_detail=edge_detail,
        start_ms=result_start,
        end_ms=result_end,
        min_combo_samples=min_combo_samples,
    )


def classify_oi_divergence(price_delta: Decimal, oi_delta: Decimal) -> str:
    """Classify same-bar price/OI movement into one requested quadrant."""

    if price_delta > 0 and oi_delta > 0:
        return "price_up_oi_up"
    if price_delta > 0 and oi_delta < 0:
        return "price_up_oi_down"
    if price_delta < 0 and oi_delta > 0:
        return "price_down_oi_up"
    if price_delta < 0 and oi_delta < 0:
        return "price_down_oi_down"
    return "flat_or_zero_delta"


def write_observations_csv(observations: list[OIDivergenceObservation], path: Path | str) -> Path:
    """Write every labeled observation to CSV."""

    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in observations:
            writer.writerow(_observation_csv_row(row))
    return output_path


def write_markdown_report(
    result: OIDivergenceResearchResult,
    path: Path | str,
    *,
    observations_csv_path: Path | str | None = None,
) -> Path:
    """Render and write the markdown research report."""

    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        render_markdown_report(result, observations_csv_path=observations_csv_path),
        encoding="utf-8",
    )
    return output_path


def render_markdown_report(
    result: OIDivergenceResearchResult,
    *,
    observations_csv_path: Path | str | None = None,
) -> str:
    """Render the OI divergence research report as markdown."""

    csv_line = (
        f"- Observation CSV: `{_display_path(Path(observations_csv_path))}`\n"
        if observations_csv_path is not None
        else ""
    )
    lines = [
        "# OI Divergence Research",
        "",
        "Scope: research only. No trade signals, strategy changes, risk changes, or trading behavior changes.",
        "",
        "## Method",
        "",
        "- Observation time: HYPE 5m candle close.",
        "- Price: current HYPE 5m close.",
        "- OI: latest stored HYPE open interest at or before the observation time.",
        "- OI delta: current observation OI minus the prior observation OI.",
        "- Funding: latest stored HYPE funding at or before the observation time.",
        "- BTC/ETH regime: latest completed 1h and 4h trend context classified as BULL, BEAR, MIXED, or UNKNOWN.",
        "- Labels: close-to-close forward returns at 5m, 15m, 1h, and 4h.",
        "- Classification: price/OI movement over the current 5m observation interval.",
        "",
        "## Sample",
        "",
        f"- Asset: `{result.asset}`",
        f"- Window start: `{_format_ms(result.start_ms)}`",
        f"- Window end: `{_format_ms(result.end_ms)}`",
        f"- Sample count: `{result.sample_count}`",
        f"- Classified observations: `{result.classified_sample_count}`",
        f"- Flat/zero-delta observations: `{result.unclassified_sample_count}`",
        csv_line.rstrip(),
        "",
        "## Conditional Returns",
        "",
        _stats_table(result.conditional_returns, key_header="Class"),
        "",
        "## Strongest Combinations",
        "",
        (
            _stats_table(result.strongest_combinations, key_header="Combination")
            if result.strongest_combinations
            else f"No combinations met the minimum sample threshold of {result.min_combo_samples}."
        ),
        "",
        "## Weakest Combinations",
        "",
        (
            _stats_table(result.weakest_combinations, key_header="Combination")
            if result.weakest_combinations
            else f"No combinations met the minimum sample threshold of {result.min_combo_samples}."
        ),
        "",
        "## Evidence Of Edge",
        "",
        f"Evidence of edge: {'YES' if result.edge_evidence else 'NO'}",
        "",
        result.edge_detail,
        "",
    ]
    return "\n".join(line for line in lines if line is not None)


class _PointLookup:
    def __init__(self, points: list[OIPoint]) -> None:
        self._points = points
        self._timestamps = [point.ts_ms for point in points]

    def latest_at(self, timestamp_ms: int) -> OIPoint | None:
        index = bisect_left(self._timestamps, timestamp_ms + 1) - 1
        if index < 0:
            return None
        return self._points[index]


class _FundingLookup:
    def __init__(
        self,
        points: list[FundingPoint],
        *,
        percentile_lookback_points: int = DEFAULT_FUNDING_PERCENTILE_LOOKBACK_POINTS,
        acceleration_lookback_points: int = DEFAULT_FUNDING_ACCELERATION_LOOKBACK_POINTS,
    ) -> None:
        self._points = points
        self._timestamps = [point.ts_ms for point in points]
        self._percentile_lookback_points = percentile_lookback_points
        self._acceleration_lookback_points = acceleration_lookback_points

    def latest_at(self, timestamp_ms: int) -> FundingPoint | None:
        index = self._latest_index(timestamp_ms)
        if index < 0:
            return None
        return self._points[index]

    def analytics_at(self, timestamp_ms: int) -> dict[str, Decimal | float | None]:
        index = self._latest_index(timestamp_ms)
        if index < 0:
            return {"percentile": None, "acceleration": None}

        latest = self._points[index]
        window_start = max(0, index + 1 - self._percentile_lookback_points)
        window_rates = [point.rate for point in self._points[window_start : index + 1]]
        percentile = _inclusive_percentile(latest.rate, window_rates)

        prior_index = index - self._acceleration_lookback_points
        acceleration = None
        if prior_index >= 0:
            acceleration = latest.rate - self._points[prior_index].rate

        return {"percentile": percentile, "acceleration": acceleration}

    def _latest_index(self, timestamp_ms: int) -> int:
        return bisect_left(self._timestamps, timestamp_ms + 1) - 1


def _load_candles_for_labels(store: Store, asset: str, start_ms: int, end_ms: int) -> list[Candle]:
    lookback_start = max(0, start_ms - FIVE_MIN_MS)
    label_end = _safe_label_end_ms(end_ms)
    return store.query_candles(asset, "5m", lookback_start, label_end)


def _safe_label_end_ms(end_ms: int) -> int:
    if end_ms >= MAX_SQLITE_INT - FOUR_HOUR_MS:
        return MAX_SQLITE_INT
    return end_ms + FOUR_HOUR_MS


def _previous_observation_oi(latest_oi_by_index: dict[int, OIPoint], index: int) -> OIPoint | None:
    return latest_oi_by_index.get(index - 1)


def _forward_return(current_price: Decimal, future_price: Decimal) -> float:
    if current_price <= 0:
        return 0.0
    return float((future_price / current_price) - Decimal("1"))


def _asset_regime(one_hour_up: Any, four_hour_up: Any) -> str:
    available = [value for value in (one_hour_up, four_hour_up) if value is not None]
    if not available:
        return "UNKNOWN"
    if all(bool(value) for value in available):
        return "BULL"
    if not any(bool(value) for value in available):
        return "BEAR"
    return "MIXED"


def _inclusive_percentile(latest_rate: Decimal, rates: list[Decimal]) -> float | None:
    if not rates:
        return None
    return (sum(1 for rate in rates if rate <= latest_rate) / len(rates)) * 100.0


def _group_stats(key: str, rows: list[OIDivergenceObservation]) -> GroupStats:
    mean_returns: dict[str, float] = {}
    median_returns: dict[str, float] = {}
    win_rates: dict[str, float] = {}
    for horizon in HORIZON_BARS:
        values = [row.forward_returns[horizon] for row in rows]
        mean_returns[horizon] = sum(values) / len(values) if values else 0.0
        median_returns[horizon] = median(values) if values else 0.0
        win_rates[horizon] = sum(1 for value in values if value > 0) / len(values) if values else 0.0
    return GroupStats(
        key=key,
        count=len(rows),
        mean_returns=mean_returns,
        median_returns=median_returns,
        win_rates=win_rates,
    )


def _edge_evidence(conditional_returns: list[GroupStats]) -> tuple[bool, str]:
    eligible = [stats for stats in conditional_returns if stats.count >= 20]
    if len(eligible) < 2:
        return False, "NO: fewer than two divergence classes have at least 20 observations."

    best_detail = None
    best_qualifying_detail = None
    for horizon in HORIZON_BARS:
        ranked = sorted(eligible, key=lambda stats: stats.mean_returns[horizon])
        weakest = ranked[0]
        strongest = ranked[-1]
        spread_bps = (strongest.mean_returns[horizon] - weakest.mean_returns[horizon]) * 10_000
        if best_detail is None or spread_bps > best_detail[0]:
            best_detail = (spread_bps, horizon, strongest, weakest)
        has_directional_split = strongest.mean_returns[horizon] > 0 and weakest.mean_returns[horizon] < 0
        has_meaningful_spread = spread_bps >= 10.0
        if (
            has_directional_split
            and has_meaningful_spread
            and (best_qualifying_detail is None or spread_bps > best_qualifying_detail[0])
        ):
            best_qualifying_detail = (spread_bps, horizon, strongest, weakest)

    detail = best_qualifying_detail if best_qualifying_detail is not None else best_detail
    assert detail is not None
    spread_bps, horizon, strongest, weakest = detail
    strongest_label = HUMAN_CLASS_LABELS.get(strongest.key, strongest.key)
    weakest_label = HUMAN_CLASS_LABELS.get(weakest.key, weakest.key)
    verdict = best_qualifying_detail is not None
    prefix = "YES" if verdict else "NO"
    descriptor = "largest qualifying" if verdict else "largest class-level"
    return (
        verdict,
        (
            f"{prefix}: {descriptor} mean-return spread is {spread_bps:.2f} bps at {horizon}; "
            f"strongest class is {strongest_label} ({_bps(strongest.mean_returns[horizon])}), "
            f"weakest class is {weakest_label} ({_bps(weakest.mean_returns[horizon])}). "
            "Evidence requires at least a 10 bps spread with positive strongest mean and negative weakest mean."
        ),
    )


def _stats_table(stats: list[GroupStats], *, key_header: str) -> str:
    rows = [
        f"| {key_header} | Count | Avg 5m | Avg 15m | Avg 1h | Avg 4h | Win 1h |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for item in stats:
        label = _md_cell(HUMAN_CLASS_LABELS.get(item.key, item.key))
        rows.append(
            "| "
            f"{label} | {item.count} | {_bps(item.mean_returns['5m'])} | "
            f"{_bps(item.mean_returns['15m'])} | {_bps(item.mean_returns['1h'])} | "
            f"{_bps(item.mean_returns['4h'])} | {item.win_rates['1h']:.2%} |"
        )
    return "\n".join(rows)


def _observation_csv_row(row: OIDivergenceObservation) -> dict[str, str | int | float | None]:
    return {
        "timestamp_ms": row.timestamp_ms,
        "timestamp_utc": _format_ms(row.timestamp_ms),
        "price": str(row.price),
        "open_interest": str(row.open_interest),
        "oi_delta": str(row.oi_delta),
        "funding": None if row.funding is None else str(row.funding),
        "funding_percentile": row.funding_percentile,
        "funding_acceleration": None if row.funding_acceleration is None else str(row.funding_acceleration),
        "btc_regime": row.btc_regime,
        "eth_regime": row.eth_regime,
        "classification": row.classification,
        "forward_return_5m": row.forward_returns["5m"],
        "forward_return_15m": row.forward_returns["15m"],
        "forward_return_1h": row.forward_returns["1h"],
        "forward_return_4h": row.forward_returns["4h"],
    }


def _format_ms(timestamp_ms: int | None) -> str:
    if timestamp_ms is None:
        return "n/a"
    return datetime.fromtimestamp(timestamp_ms / 1000, tz=UTC).isoformat()


def _bps(value: float) -> str:
    return f"{value * 10_000:.2f} bps"


def _md_cell(value: str) -> str:
    return value.replace("|", "\\|")


def _display_path(path: Path) -> str:
    return str(path).replace("\\", "/")
