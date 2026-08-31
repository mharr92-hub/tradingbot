"""Offline HYPE range-sweep strategy research.

This module is research-only. It detects historical range candidates and
evaluates sweep/reclaim trades without creating live signals, sizing positions,
changing strategy config, or placing orders.
"""
from __future__ import annotations

import csv
from bisect import bisect_left
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from statistics import mean
from typing import Any

from ..data.store import DEFAULT_DB_PATH, OIPoint, Store
from ..exchange.market_data import Candle
from ..indicators.atr import atr
from ..indicators.cross_asset import build_cross_asset_context

FIVE_MIN_MS = 5 * 60 * 1000
MAX_SQLITE_INT = 9_223_372_036_854_775_807

RANGE_CSV_FIELDS = (
    "range_id",
    "start_ts_ms",
    "start_utc",
    "end_ts_ms",
    "end_utc",
    "range_high",
    "range_low",
    "range_mid",
    "range_width",
    "touch_count_high",
    "touch_count_low",
    "inside_ratio",
    "atr_stop_distance",
    "volume_build",
    "oi_build",
)

TRADE_CSV_FIELDS = (
    "range_id",
    "side",
    "entry_ts_ms",
    "entry_utc",
    "entry_price",
    "stop_price",
    "tp1",
    "tp2",
    "exit_ts_ms",
    "exit_utc",
    "exit_price",
    "exit_reason",
    "r_multiple",
    "btc_regime",
)


class RangeSweepResearchError(RuntimeError):
    """Raised when range-sweep research cannot be produced from local data."""


@dataclass(frozen=True)
class RangeSweepConfig:
    """Conservative range-sweep research parameters."""

    lookback_bars: int = 96
    min_bars_inside: int = 72
    min_inside_ratio: float = 0.80
    min_touches_each_side: int = 2
    atr_period: int = 14
    atr_stop_multiple: Decimal = Decimal("1.0")
    touch_tolerance_atr: Decimal = Decimal("0.35")
    min_rejection_wick_atr: Decimal = Decimal("0.20")
    stop_buffer_atr: Decimal = Decimal("0.10")
    max_trade_horizon_bars: int = 96
    accept_outside_bars: int = 2


@dataclass(frozen=True)
class DetectedRange:
    """One valid range candidate."""

    range_id: int
    start_index: int
    end_index: int
    start_ts_ms: int
    end_ts_ms: int
    range_high: Decimal
    range_low: Decimal
    range_mid: Decimal
    range_width: Decimal
    touch_count_high: int
    touch_count_low: int
    inside_ratio: float
    atr_stop_distance: Decimal
    volume_build: bool
    oi_build: bool | None


@dataclass(frozen=True)
class CandidateTrade:
    """One simulated sweep/reclaim trade."""

    range_id: int
    side: str
    entry_index: int
    entry_ts_ms: int
    entry_price: Decimal
    stop_price: Decimal
    tp1: Decimal
    tp2: Decimal
    exit_ts_ms: int
    exit_price: Decimal
    exit_reason: str
    r_multiple: float
    btc_regime: str


@dataclass(frozen=True)
class SideStats:
    """Research stats for one side."""

    side: str
    trade_count: int
    win_rate: float
    profit_factor: float
    average_r: float
    max_drawdown_r: float


@dataclass(frozen=True)
class RangeSweepResearchResult:
    """Complete range-sweep research output."""

    asset: str
    ranges: list[DetectedRange]
    trades: list[CandidateTrade]
    long_stats: SideStats
    short_stats: SideStats
    total_stats: SideStats
    worth_promoting_to_paper: bool
    promotion_detail: str
    start_ms: int | None
    end_ms: int | None


def run_range_sweep_research(
    db_path: Path | str = DEFAULT_DB_PATH,
    *,
    asset: str = "HYPE",
    start_ms: int = 0,
    end_ms: int = MAX_SQLITE_INT,
    config: RangeSweepConfig | None = None,
) -> RangeSweepResearchResult:
    """Load persisted data and run the offline range-sweep candidate research."""

    cfg = config or RangeSweepConfig()
    with Store(Path(db_path), migrate=False) as store:
        candles = store.query_candles(asset, "5m", start_ms, end_ms)
        if not candles:
            raise RangeSweepResearchError(f"No {asset} 5m candles found in {db_path}")
        oi_points = store.read_open_interest(asset, 0, end_ms)
        btc_candles = [
            *store.query_candles("BTC", "1h", 0, end_ms),
            *store.query_candles("BTC", "4h", 0, end_ms),
        ]

    ranges = detect_ranges(candles, oi_points=oi_points, config=cfg)
    trades = generate_candidate_trades(candles, ranges, btc_candles=btc_candles, config=cfg)
    return summarize_result(asset, candles, ranges, trades)


def detect_ranges(
    candles: list[Candle],
    *,
    oi_points: list[OIPoint] | None = None,
    config: RangeSweepConfig | None = None,
) -> list[DetectedRange]:
    """Detect valid historical ranges from HYPE 5m candles."""

    cfg = config or RangeSweepConfig()
    ordered = sorted(candles, key=lambda candle: candle.open_ts_ms)
    if len(ordered) < cfg.lookback_bars + 1:
        return []

    atr_values = atr(
        [candle.h for candle in ordered],
        [candle.l for candle in ordered],
        [candle.c for candle in ordered],
        cfg.atr_period,
    )
    oi_lookup = _PointLookup(sorted(oi_points or [], key=lambda point: point.ts_ms))
    candidates: list[DetectedRange] = []

    for end_index in range(cfg.lookback_bars - 1, len(ordered)):
        start_index = end_index - cfg.lookback_bars + 1
        window = ordered[start_index : end_index + 1]
        current_atr = atr_values[end_index]
        if current_atr <= 0:
            continue

        range_high = max(candle.h for candle in window)
        range_low = min(candle.l for candle in window)
        range_width = range_high - range_low
        atr_stop_distance = current_atr * cfg.atr_stop_multiple
        if range_width < atr_stop_distance * Decimal("2"):
            continue

        tolerance = max(current_atr * cfg.touch_tolerance_atr, range_width * Decimal("0.03"))
        high_touch = [
            candle
            for candle in window
            if candle.h >= range_high - tolerance and candle.c <= range_high - (tolerance / Decimal("2"))
        ]
        low_touch = [
            candle
            for candle in window
            if candle.l <= range_low + tolerance and candle.c >= range_low + (tolerance / Decimal("2"))
        ]
        if len(high_touch) < cfg.min_touches_each_side or len(low_touch) < cfg.min_touches_each_side:
            continue

        inside_count = sum(1 for candle in window if range_low <= candle.c <= range_high)
        inside_ratio = inside_count / len(window)
        if inside_count < cfg.min_bars_inside or inside_ratio < cfg.min_inside_ratio:
            continue

        volume_build = _second_half_mean([candle.v for candle in window]) >= _first_half_mean([candle.v for candle in window])
        oi_build = _oi_builds(oi_lookup, window)
        if not volume_build and oi_build is not True:
            continue

        candidates.append(
            DetectedRange(
                range_id=0,
                start_index=start_index,
                end_index=end_index,
                start_ts_ms=window[0].open_ts_ms,
                end_ts_ms=window[-1].open_ts_ms + FIVE_MIN_MS,
                range_high=range_high,
                range_low=range_low,
                range_mid=(range_high + range_low) / Decimal("2"),
                range_width=range_width,
                touch_count_high=len(high_touch),
                touch_count_low=len(low_touch),
                inside_ratio=inside_ratio,
                atr_stop_distance=atr_stop_distance,
                volume_build=volume_build,
                oi_build=oi_build,
            )
        )

    return _dedupe_ranges(candidates)


def generate_candidate_trades(
    candles: list[Candle],
    ranges: list[DetectedRange],
    *,
    btc_candles: list[Candle] | None = None,
    config: RangeSweepConfig | None = None,
) -> list[CandidateTrade]:
    """Generate and simulate range-sweep candidate trades."""

    cfg = config or RangeSweepConfig()
    ordered = sorted(candles, key=lambda candle: candle.open_ts_ms)
    if not ordered or not ranges:
        return []

    atr_values = atr(
        [candle.h for candle in ordered],
        [candle.l for candle in ordered],
        [candle.c for candle in ordered],
        cfg.atr_period,
    )
    execution_rows = [{"ts_ms": candle.open_ts_ms + FIVE_MIN_MS} for candle in ordered]
    cross_asset = build_cross_asset_context(execution_rows, btc_candles=btc_candles or [])
    trades: list[CandidateTrade] = []
    used_range_ids: set[int] = set()

    for detected_range in ranges:
        if detected_range.range_id in used_range_ids:
            continue
        search_start = detected_range.end_index + 1
        search_end = min(len(ordered), search_start + cfg.max_trade_horizon_bars)
        outside_bars = 0
        for index in range(search_start, search_end):
            candle = ordered[index]
            btc_regime = _btc_regime(cross_asset, index)
            if candle.c < detected_range.range_low or candle.c > detected_range.range_high:
                outside_bars += 1
            else:
                outside_bars = 0
            if outside_bars >= cfg.accept_outside_bars:
                break

            current_atr = atr_values[index]
            if current_atr <= 0:
                continue

            if _long_setup(candle, detected_range, current_atr, cfg) and btc_regime != "BEAR":
                trade = _simulate_trade(
                    ordered,
                    detected_range,
                    side="long",
                    entry_index=index,
                    stop_price=candle.l - (current_atr * cfg.stop_buffer_atr),
                    btc_regime=btc_regime,
                    config=cfg,
                )
                trades.append(trade)
                used_range_ids.add(detected_range.range_id)
                break

            if _short_setup(candle, detected_range, current_atr, cfg) and btc_regime == "BEAR":
                trade = _simulate_trade(
                    ordered,
                    detected_range,
                    side="short",
                    entry_index=index,
                    stop_price=candle.h + (current_atr * cfg.stop_buffer_atr),
                    btc_regime=btc_regime,
                    config=cfg,
                )
                trades.append(trade)
                used_range_ids.add(detected_range.range_id)
                break

    return trades


def summarize_result(
    asset: str,
    candles: list[Candle],
    ranges: list[DetectedRange],
    trades: list[CandidateTrade],
) -> RangeSweepResearchResult:
    """Summarize range-sweep candidate trades."""

    long_stats = _side_stats("long", [trade for trade in trades if trade.side == "long"])
    short_stats = _side_stats("short", [trade for trade in trades if trade.side == "short"])
    total_stats = _side_stats("total", trades)
    worth_promoting, detail = _promotion_verdict(total_stats, long_stats, short_stats)
    ordered = sorted(candles, key=lambda candle: candle.open_ts_ms)
    return RangeSweepResearchResult(
        asset=asset,
        ranges=ranges,
        trades=trades,
        long_stats=long_stats,
        short_stats=short_stats,
        total_stats=total_stats,
        worth_promoting_to_paper=worth_promoting,
        promotion_detail=detail,
        start_ms=ordered[0].open_ts_ms if ordered else None,
        end_ms=ordered[-1].open_ts_ms + FIVE_MIN_MS if ordered else None,
    )


def write_ranges_csv(ranges: list[DetectedRange], path: Path | str) -> Path:
    """Write detected ranges to CSV."""

    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=RANGE_CSV_FIELDS)
        writer.writeheader()
        for detected_range in ranges:
            writer.writerow(_range_csv_row(detected_range))
    return output_path


def write_trades_csv(trades: list[CandidateTrade], path: Path | str) -> Path:
    """Write candidate trades to CSV."""

    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=TRADE_CSV_FIELDS)
        writer.writeheader()
        for trade in trades:
            writer.writerow(_trade_csv_row(trade))
    return output_path


def write_markdown_report(
    result: RangeSweepResearchResult,
    path: Path | str,
    *,
    ranges_csv_path: Path | str | None = None,
    trades_csv_path: Path | str | None = None,
) -> Path:
    """Render and write the markdown research report."""

    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        render_markdown_report(result, ranges_csv_path=ranges_csv_path, trades_csv_path=trades_csv_path),
        encoding="utf-8",
    )
    return output_path


def render_markdown_report(
    result: RangeSweepResearchResult,
    *,
    ranges_csv_path: Path | str | None = None,
    trades_csv_path: Path | str | None = None,
) -> str:
    """Render a concise HYPE range-sweep research report."""

    lines = [
        "# HYPE Range Sweep Strategy",
        "",
        "Scope: research only. No live trading, order placement, strategy tuning, risk sizing, or existing behavior changes.",
        "",
        "## Rules",
        "",
        "- Detect a range from HYPE 5m candles with at least two rejected touches near the high and low.",
        "- Require the range width to be at least 2x ATR stop distance.",
        "- Require enough closes inside the range and volume or OI build inside the range.",
        "- Long: price sweeps below range low, closes back inside, prints a rejection wick, and BTC is not bearish.",
        "- Short: price sweeps above range high, closes back inside, prints a rejection wick, and BTC is bearish.",
        "- Entry is the reclaim candle close. TP1 is range midpoint, TP2 is the opposite side, and stop is outside the sweep wick.",
        "- Candidate trades split risk evenly: half exits at TP1 and half at TP2 or stop.",
        "",
        "## Sample",
        "",
        f"- Asset: `{result.asset}`",
        f"- Window start: `{_format_ms(result.start_ms)}`",
        f"- Window end: `{_format_ms(result.end_ms)}`",
        f"- Ranges detected: `{len(result.ranges)}`",
        f"- Candidate trades: `{len(result.trades)}`",
    ]
    if ranges_csv_path is not None:
        lines.append(f"- Ranges CSV: `{Path(ranges_csv_path).as_posix()}`")
    if trades_csv_path is not None:
        lines.append(f"- Trades CSV: `{Path(trades_csv_path).as_posix()}`")
    lines.extend(
        [
            "",
            "## Results",
            "",
            "| Side | Trades | Win rate | PF | Avg R | Max DD R |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
            _stats_row(result.long_stats),
            _stats_row(result.short_stats),
            _stats_row(result.total_stats),
            "",
            "## Recent Ranges",
            "",
            _ranges_table(result.ranges[-10:]),
            "",
            "## Candidate Trades",
            "",
            _trades_table(result.trades[-25:]),
            "",
            "## Promotion Verdict",
            "",
            f"Worth promoting to paper strategy: **{'YES' if result.worth_promoting_to_paper else 'NO'}**",
            "",
            result.promotion_detail,
            "",
        ]
    )
    return "\n".join(lines)


def _dedupe_ranges(candidates: list[DetectedRange]) -> list[DetectedRange]:
    deduped: list[DetectedRange] = []
    last_end = -1
    for candidate in candidates:
        if candidate.start_index <= last_end:
            prior = deduped[-1]
            if _range_quality(candidate) <= _range_quality(prior):
                continue
            deduped[-1] = candidate
            last_end = candidate.end_index
            continue
        deduped.append(candidate)
        last_end = candidate.end_index

    return [
        DetectedRange(
            range_id=index + 1,
            start_index=item.start_index,
            end_index=item.end_index,
            start_ts_ms=item.start_ts_ms,
            end_ts_ms=item.end_ts_ms,
            range_high=item.range_high,
            range_low=item.range_low,
            range_mid=item.range_mid,
            range_width=item.range_width,
            touch_count_high=item.touch_count_high,
            touch_count_low=item.touch_count_low,
            inside_ratio=item.inside_ratio,
            atr_stop_distance=item.atr_stop_distance,
            volume_build=item.volume_build,
            oi_build=item.oi_build,
        )
        for index, item in enumerate(deduped)
    ]


def _range_quality(detected_range: DetectedRange) -> float:
    return detected_range.inside_ratio + (detected_range.touch_count_high + detected_range.touch_count_low) / 100.0


def _long_setup(candle: Candle, detected_range: DetectedRange, current_atr: Decimal, cfg: RangeSweepConfig) -> bool:
    lower_wick = min(candle.o, candle.c) - candle.l
    return (
        candle.l < detected_range.range_low
        and detected_range.range_low < candle.c < detected_range.range_high
        and lower_wick >= current_atr * cfg.min_rejection_wick_atr
    )


def _short_setup(candle: Candle, detected_range: DetectedRange, current_atr: Decimal, cfg: RangeSweepConfig) -> bool:
    upper_wick = candle.h - max(candle.o, candle.c)
    return (
        candle.h > detected_range.range_high
        and detected_range.range_low < candle.c < detected_range.range_high
        and upper_wick >= current_atr * cfg.min_rejection_wick_atr
    )


def _simulate_trade(
    candles: list[Candle],
    detected_range: DetectedRange,
    *,
    side: str,
    entry_index: int,
    stop_price: Decimal,
    btc_regime: str,
    config: RangeSweepConfig,
) -> CandidateTrade:
    entry_candle = candles[entry_index]
    entry_price = entry_candle.c
    tp1 = detected_range.range_mid
    tp2 = detected_range.range_high if side == "long" else detected_range.range_low
    risk = abs(entry_price - stop_price)
    if risk <= 0:
        risk = Decimal("0.00000001")

    tp1_hit = False
    realized_r = Decimal("0")
    exit_price = entry_price
    exit_reason = "end_of_horizon"
    exit_ts_ms = entry_candle.open_ts_ms + FIVE_MIN_MS

    for candle in candles[entry_index + 1 : min(len(candles), entry_index + 1 + config.max_trade_horizon_bars)]:
        exit_ts_ms = candle.open_ts_ms + FIVE_MIN_MS
        stop_hit = candle.l <= stop_price if side == "long" else candle.h >= stop_price
        tp1_hit_now = candle.h >= tp1 if side == "long" else candle.l <= tp1
        tp2_hit_now = candle.h >= tp2 if side == "long" else candle.l <= tp2

        if stop_hit:
            exit_price = stop_price
            realized_r += Decimal("-0.5") if tp1_hit else Decimal("-1")
            exit_reason = "stop"
            break
        if not tp1_hit and tp1_hit_now:
            tp1_hit = True
            realized_r += (_side_pnl(tp1, entry_price, side) / risk) * Decimal("0.5")
        if tp2_hit_now:
            exit_price = tp2
            realized_r += (_side_pnl(tp2, entry_price, side) / risk) * (Decimal("0.5") if tp1_hit else Decimal("1"))
            exit_reason = "tp2" if tp1_hit else "tp2_before_tp1"
            break
        if _accepted_outside(candle, detected_range, side):
            exit_price = candle.c
            realized_r += (_side_pnl(exit_price, entry_price, side) / risk) * (Decimal("0.5") if tp1_hit else Decimal("1"))
            exit_reason = "accepted_outside_range"
            break
        exit_price = candle.c
    else:
        realized_r += (_side_pnl(exit_price, entry_price, side) / risk) * (Decimal("0.5") if tp1_hit else Decimal("1"))

    return CandidateTrade(
        range_id=detected_range.range_id,
        side=side,
        entry_index=entry_index,
        entry_ts_ms=entry_candle.open_ts_ms + FIVE_MIN_MS,
        entry_price=entry_price,
        stop_price=stop_price,
        tp1=tp1,
        tp2=tp2,
        exit_ts_ms=exit_ts_ms,
        exit_price=exit_price,
        exit_reason=exit_reason,
        r_multiple=float(realized_r),
        btc_regime=btc_regime,
    )


def _accepted_outside(candle: Candle, detected_range: DetectedRange, side: str) -> bool:
    if side == "long":
        return candle.c < detected_range.range_low
    return candle.c > detected_range.range_high


def _side_pnl(exit_price: Decimal, entry_price: Decimal, side: str) -> Decimal:
    return exit_price - entry_price if side == "long" else entry_price - exit_price


def _btc_regime(cross_asset: dict[str, Any], index: int) -> str:
    one_hour = cross_asset["btc_1h_trend_up"][index]
    four_hour = cross_asset["btc_4h_trend_up"][index]
    available = [value for value in (one_hour, four_hour) if value is not None]
    if not available:
        return "UNKNOWN"
    if all(bool(value) for value in available):
        return "BULL"
    if not any(bool(value) for value in available):
        return "BEAR"
    return "MIXED"


def _side_stats(side: str, trades: list[CandidateTrade]) -> SideStats:
    if not trades:
        return SideStats(side=side, trade_count=0, win_rate=0.0, profit_factor=0.0, average_r=0.0, max_drawdown_r=0.0)

    wins = [trade.r_multiple for trade in trades if trade.r_multiple > 0]
    losses = [trade.r_multiple for trade in trades if trade.r_multiple < 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    profit_factor = float("inf") if gross_win > 0 and gross_loss == 0 else (gross_win / gross_loss if gross_loss else 0.0)
    return SideStats(
        side=side,
        trade_count=len(trades),
        win_rate=len(wins) / len(trades),
        profit_factor=profit_factor,
        average_r=mean(trade.r_multiple for trade in trades),
        max_drawdown_r=_max_drawdown([trade.r_multiple for trade in trades]),
    )


def _max_drawdown(values: list[float]) -> float:
    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    for value in values:
        equity += value
        peak = max(peak, equity)
        max_dd = min(max_dd, equity - peak)
    return max_dd


def _promotion_verdict(total: SideStats, long_stats: SideStats, short_stats: SideStats) -> tuple[bool, str]:
    if total.trade_count < 20:
        return False, "NO: fewer than 20 candidate trades were generated; sample is too thin for paper promotion."
    if total.profit_factor < 1.20 or total.average_r <= 0:
        return False, "NO: total PF or average R does not clear the minimum research gate."
    if long_stats.trade_count >= 10 and long_stats.profit_factor < 1.10:
        return False, "NO: long side has enough sample to evaluate but does not clear PF 1.10."
    if short_stats.trade_count >= 10 and short_stats.profit_factor < 1.00:
        return False, "NO: short side has enough sample to evaluate but is not break-even."
    return True, "YES: sample, total PF, and average R clear the conservative research gate for paper-only promotion."


class _PointLookup:
    def __init__(self, points: list[OIPoint]) -> None:
        self._points = points
        self._timestamps = [point.ts_ms for point in points]

    def latest_at(self, timestamp_ms: int) -> OIPoint | None:
        index = bisect_left(self._timestamps, timestamp_ms + 1) - 1
        if index < 0:
            return None
        return self._points[index]


def _oi_builds(lookup: _PointLookup, window: list[Candle]) -> bool | None:
    start = lookup.latest_at(window[0].open_ts_ms)
    end = lookup.latest_at(window[-1].open_ts_ms + FIVE_MIN_MS)
    if start is None or end is None:
        return None
    return end.oi >= start.oi


def _first_half_mean(values: list[Decimal]) -> Decimal:
    half = max(1, len(values) // 2)
    return sum(values[:half]) / Decimal(half)


def _second_half_mean(values: list[Decimal]) -> Decimal:
    half = max(1, len(values) // 2)
    tail = values[half:] or values
    return sum(tail) / Decimal(len(tail))


def _range_csv_row(detected_range: DetectedRange) -> dict[str, str | int | float | None]:
    return {
        "range_id": detected_range.range_id,
        "start_ts_ms": detected_range.start_ts_ms,
        "start_utc": _format_ms(detected_range.start_ts_ms),
        "end_ts_ms": detected_range.end_ts_ms,
        "end_utc": _format_ms(detected_range.end_ts_ms),
        "range_high": str(detected_range.range_high),
        "range_low": str(detected_range.range_low),
        "range_mid": str(detected_range.range_mid),
        "range_width": str(detected_range.range_width),
        "touch_count_high": detected_range.touch_count_high,
        "touch_count_low": detected_range.touch_count_low,
        "inside_ratio": detected_range.inside_ratio,
        "atr_stop_distance": str(detected_range.atr_stop_distance),
        "volume_build": int(detected_range.volume_build),
        "oi_build": None if detected_range.oi_build is None else int(detected_range.oi_build),
    }


def _trade_csv_row(trade: CandidateTrade) -> dict[str, str | int | float]:
    return {
        "range_id": trade.range_id,
        "side": trade.side,
        "entry_ts_ms": trade.entry_ts_ms,
        "entry_utc": _format_ms(trade.entry_ts_ms),
        "entry_price": str(trade.entry_price),
        "stop_price": str(trade.stop_price),
        "tp1": str(trade.tp1),
        "tp2": str(trade.tp2),
        "exit_ts_ms": trade.exit_ts_ms,
        "exit_utc": _format_ms(trade.exit_ts_ms),
        "exit_price": str(trade.exit_price),
        "exit_reason": trade.exit_reason,
        "r_multiple": trade.r_multiple,
        "btc_regime": trade.btc_regime,
    }


def _stats_row(stats: SideStats) -> str:
    pf = "inf" if stats.profit_factor == float("inf") else f"{stats.profit_factor:.2f}"
    return (
        f"| {stats.side} | {stats.trade_count} | {stats.win_rate:.1%} | {pf} | "
        f"{stats.average_r:.2f} | {stats.max_drawdown_r:.2f} |"
    )


def _ranges_table(ranges: list[DetectedRange]) -> str:
    if not ranges:
        return "No valid ranges detected."
    lines = [
        "| ID | End UTC | Low | Mid | High | Width | Touches | Inside |",
        "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for detected_range in ranges:
        lines.append(
            f"| {detected_range.range_id} | {_format_ms(detected_range.end_ts_ms)} | "
            f"{detected_range.range_low} | {detected_range.range_mid} | {detected_range.range_high} | "
            f"{detected_range.range_width} | {detected_range.touch_count_low}/{detected_range.touch_count_high} | "
            f"{detected_range.inside_ratio:.1%} |"
        )
    return "\n".join(lines)


def _trades_table(trades: list[CandidateTrade]) -> str:
    if not trades:
        return "No candidate trades generated."
    lines = [
        "| Range | Side | Entry UTC | Entry | Stop | TP1 | TP2 | Exit | R | BTC |",
        "| ---: | --- | --- | ---: | ---: | ---: | ---: | --- | ---: | --- |",
    ]
    for trade in trades:
        lines.append(
            f"| {trade.range_id} | {trade.side} | {_format_ms(trade.entry_ts_ms)} | {trade.entry_price} | "
            f"{trade.stop_price} | {trade.tp1} | {trade.tp2} | {trade.exit_reason} | "
            f"{trade.r_multiple:.2f} | {trade.btc_regime} |"
        )
    return "\n".join(lines)


def _format_ms(timestamp_ms: int | None) -> str:
    if timestamp_ms is None:
        return "n/a"
    return datetime.fromtimestamp(timestamp_ms / 1000, tz=UTC).isoformat()
