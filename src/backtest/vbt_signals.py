"""Offline feature and signal series builders.

The name is retained for the planned vectorbt integration, but Phase 1B keeps
the implementation dependency-light and list-based.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..indicators.atr import atr
from ..indicators.cross_asset import build_cross_asset_context
from ..indicators.ema import ema
from ..indicators.regime import Regime, RegimeResult, RegimeSnapshot, classify
from ..indicators.squeeze import bb_width_percentile, squeeze_state
from ..indicators.volume import rel_volume
from ..signals.long_signal import LongSignal
from ..signals.short_signal import ShortSignal

FIVE_MIN_MS = 5 * 60 * 1000
TIMEFRAME_MS = {
    "5m": FIVE_MIN_MS,
    "15m": 15 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "4h": 4 * 60 * 60 * 1000,
}


@dataclass(frozen=True)
class FeatureRow:
    """One backtest feature row."""

    ts_ms: int
    asset: str
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


def build_features(
    candles: Any,
    cfg: Any,
    *,
    btc_candles: Any | None = None,
    eth_candles: Any | None = None,
) -> dict[str, Any]:
    """Build indicators and timeframe-stack context from historical candles."""

    rows = [_row(candle) for candle in sorted(candles, key=lambda item: _get(item, "open_ts_ms", 0))]
    highs = [row.high for row in rows]
    lows = [row.low for row in rows]
    closes = [row.close for row in rows]
    volumes = [row.volume for row in rows]

    atr_values = atr(highs, lows, closes, int(_nested_cfg(cfg, ("indicators", "atr_period"), 14)))
    ema20 = ema(closes, 20)
    ema50 = ema(closes, 50)
    ema200 = ema(closes, 200)
    rel_volumes = [rel_volume(volumes[: index + 1], 50) for index in range(len(rows))]
    squeeze_up: list[bool] = []
    squeeze_down: list[bool] = []
    bb_percentiles: list[Decimal] = []
    for index in range(len(rows)):
        state = squeeze_state(closes[: index + 1], highs[: index + 1], lows[: index + 1], min_release_bars=4)
        fallback_up = index >= 20 and closes[index] > max(highs[index - 20 : index]) and rel_volumes[index] >= Decimal("1.1")
        fallback_down = index >= 20 and closes[index] < min(lows[index - 20 : index]) and rel_volumes[index] >= Decimal("1.5")
        squeeze_up.append((state.just_released and state.released_direction == "up") or fallback_up)
        squeeze_down.append((state.just_released and state.released_direction == "down") or fallback_down)
        bb_percentiles.append(bb_width_percentile(closes[: index + 1], lookback=100))

    tf_context = _timeframe_context(rows)
    cross_asset_context = build_cross_asset_context(rows, btc_candles=btc_candles, eth_candles=eth_candles)
    return {
        "asset": rows[0].asset if rows else "HYPE",
        "timeframe_stack": {
            "execution": "5m",
            "confirmation": "15m",
            "trend": "1h",
            "regime": "4h",
        },
        "rows": rows,
        "ts_ms": [row.ts_ms for row in rows],
        "open": [row.open for row in rows],
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": volumes,
        "atr": atr_values,
        "ema20": ema20,
        "ema50": ema50,
        "ema200": ema200,
        "rel_volume": rel_volumes,
        "squeeze_released_up": squeeze_up,
        "squeeze_released_down": squeeze_down,
        "bb_width_percentile": bb_percentiles,
        "confirmation_15m": tf_context["15m"],
        "trend_1h": tf_context["1h"],
        "regime_4h": tf_context["4h"],
        "cross_asset": cross_asset_context,
        "btc_1h_trend": cross_asset_context["btc_1h"],
        "btc_4h_trend": cross_asset_context["btc_4h"],
        "eth_1h_trend": cross_asset_context["eth_1h"],
        "eth_4h_trend": cross_asset_context["eth_4h"],
    }


def classify_results_series(features: dict[str, Any], cfg: Any) -> list[RegimeResult]:
    """Classify each execution bar using closed HYPE and BTC/ETH context."""

    return [classify(regime_snapshot_from_features(features, index), cfg) for index in range(len(features.get("close", [])))]


def classify_series(features: dict[str, Any], cfg: Any) -> list[str]:
    """Classify each execution bar using closed higher-timeframe context."""

    return [result.regime.value for result in classify_results_series(features, cfg)]


def regime_snapshot_from_features(features: dict[str, Any], index: int) -> RegimeSnapshot:
    """Build the regime classifier snapshot for one feature row."""

    closes = features.get("close", [])
    rel_volumes = features.get("rel_volume", [])
    trend = features.get("trend_1h", {})
    cross_asset = features.get("cross_asset", {})
    close = _list_value(closes, index, Decimal("0"))
    h1_ema20 = _list_value(trend.get("ema20", []), index, close)
    h1_ema50 = _list_value(trend.get("ema50", []), index, h1_ema20)
    h1_ema200 = _list_value(trend.get("ema200", []), index, h1_ema50)
    structure = 50.0
    if close > h1_ema20 > h1_ema50:
        structure += 30.0
    if close > h1_ema200:
        structure += 10.0
    if close < h1_ema50:
        structure -= 35.0
    btc_1h_up = _list_value(cross_asset.get("btc_1h_trend_up", []), index, None)
    btc_4h_up = _list_value(cross_asset.get("btc_4h_trend_up", []), index, None)
    eth_1h_up = _list_value(cross_asset.get("eth_1h_trend_up", []), index, None)
    eth_4h_up = _list_value(cross_asset.get("eth_4h_trend_up", []), index, None)
    return RegimeSnapshot(
        ts_ms=int(features["ts_ms"][index]),
        asset=str(features.get("asset", "HYPE")),
        structure_score=max(0.0, min(100.0, structure)),
        btc_trend_1h_up=btc_1h_up,
        btc_trend_4h_up=btc_4h_up,
        eth_trend_1h_up=eth_1h_up,
        eth_trend_4h_up=eth_4h_up,
        btc_trend_up=_list_value(cross_asset.get("btc_trend_up", []), index, None),
        eth_trend_up=_list_value(cross_asset.get("eth_trend_up", []), index, None),
        btc_momentum_24h=float(_list_value(cross_asset.get("btc_momentum_24h", []), index, 0.0) or 0.0),
        eth_momentum_24h=float(_list_value(cross_asset.get("eth_momentum_24h", []), index, 0.0) or 0.0),
        btc_drawdown_24h=float(_list_value(cross_asset.get("btc_drawdown_24h", []), index, 0.0) or 0.0),
        volatility_relative=float(_list_value(rel_volumes, index, Decimal("1")) or 1),
        squeeze_released=bool(features["squeeze_released_up"][index] or features["squeeze_released_down"][index]),
        bb_width_percentile=float(features["bb_width_percentile"][index] or 0),
        price=float(close),
        h1_ema20=float(h1_ema20),
        volume_relative=float(_list_value(rel_volumes, index, Decimal("1")) or 1),
        oi_rising=close >= _list_value(closes, max(0, index - 1), close),
        price_rising=close >= _list_value(closes, max(0, index - 1), close),
    )


def long_signal_series(
    features: dict[str, Any], regime_series: Any, cfg: Any
) -> tuple[list[bool], list[bool]]:
    """Return long entry/exit boolean series using LongSignal."""

    entries: list[bool] = []
    exits: list[bool] = []
    signal = LongSignal(cfg)
    for index in range(len(features.get("close", []))):
        snap = _signal_snapshot(features, index, side="long")
        regime = regime_series[index] if index < len(regime_series) else Regime.CHOP.value
        decision = signal.check(snap, regime)
        confirmation_ok = bool(snap["confirmation_up"])
        entries.append(bool(decision.fire and confirmation_ok))
        exits.append(str(regime) in {Regime.BEAR.value, Regime.RISK_OFF.value} or bool(snap["confirmation_down"]))
    return entries, exits


def short_signal_series(
    features: dict[str, Any], regime_series: Any, cfg: Any
) -> tuple[list[bool], list[bool]]:
    """Return short entry/exit boolean series using ShortSignal."""

    entries: list[bool] = []
    exits: list[bool] = []
    signal = ShortSignal(cfg)
    for index in range(len(features.get("close", []))):
        snap = _signal_snapshot(features, index, side="short")
        regime = regime_series[index] if index < len(regime_series) else Regime.CHOP.value
        decision = signal.check(snap, regime)
        confirmation_ok = bool(snap["confirmation_down"])
        entries.append(bool(decision.fire and confirmation_ok))
        exits.append(str(regime) in {Regime.BULL.value, Regime.STRONG_BULL.value, Regime.PARABOLIC.value} or bool(snap["confirmation_up"]))
    return entries, exits


def signal_snapshot(features: dict[str, Any], index: int, side: str = "long") -> dict[str, Any]:
    """Expose the exact signal snapshot used by the backtest engine."""

    return _signal_snapshot(features, index, side=side)


def _signal_snapshot(features: dict[str, Any], index: int, *, side: str) -> dict[str, Any]:
    close = features["close"][index]
    previous = _list_value(features["close"], max(0, index - 1), close)
    trend = features.get("trend_1h", {})
    confirmation = features.get("confirmation_15m", {})
    h1_ema20 = _list_value(trend.get("ema20", []), index, close)
    h1_ema50 = _list_value(trend.get("ema50", []), index, h1_ema20)
    c15_close = _list_value(confirmation.get("close", []), index, close)
    c15_ema20 = _list_value(confirmation.get("ema20", []), index, c15_close)
    r4_close = _list_value(features.get("regime_4h", {}).get("close", []), index, close)
    r4_ema20 = _list_value(features.get("regime_4h", {}).get("ema20", []), index, r4_close)
    rel_vol = features["rel_volume"][index]
    macro = _cross_asset_snapshot(features, index)
    snap = {
        "asset": features.get("asset", "HYPE"),
        "timestamp": features["ts_ms"][index],
        "price": close,
        "h1_ema20": h1_ema20,
        "h1_ema50": h1_ema50,
        "squeeze_released_up": bool(features["squeeze_released_up"][index]),
        "squeeze_released": bool(features["squeeze_released_up"][index]),
        "rel_volume": rel_vol,
        "oi_rising": close >= previous,
        "funding": None,
        "spread_bps": None,
        "slippage_est_bps": None,
        "run_pct_5m": Decimal("0") if previous <= 0 else (close / previous) - Decimal("1"),
        "confirmation_up": c15_close >= c15_ema20,
        "confirmation_down": c15_close <= c15_ema20,
        "timeframe_stack": {
            "execution": "5m",
            "confirmation": "15m",
            "trend": "1h",
            "regime": "4h",
        },
        "execution_5m": {
            "open": features["open"][index],
            "high": features["high"][index],
            "low": features["low"][index],
            "close": close,
            "volume": features["volume"][index],
            "atr": features["atr"][index],
        },
        "confirmation_15m": {
            "close": c15_close,
            "ema20": c15_ema20,
            "aligned_up": c15_close >= c15_ema20,
            "aligned_down": c15_close <= c15_ema20,
            "rel_volume": rel_vol,
            "rejecting_breakout": c15_close < c15_ema20,
            "confirms_breakdown": c15_close <= c15_ema20,
        },
        "trend_1h": {
            "ema20": h1_ema20,
            "ema50": h1_ema50,
            "close": _list_value(trend.get("close", []), index, close),
        },
        "regime_4h": {
            "close": r4_close,
            "ema20": r4_ema20,
        },
        "btc_eth_state": macro,
    }
    if side == "short":
        btc_eth_weak = _btc_eth_weak(features, index)
        snap.update(
            {
                "breakdown_5m": bool(features["squeeze_released_down"][index]),
                "downside_vol_expansion": bool(features["squeeze_released_down"][index]),
                "bearish_structure": close < h1_ema50,
            }
        )
        if btc_eth_weak is not None:
            snap["btc_eth_weak"] = btc_eth_weak
    return snap


def _cross_asset_snapshot(features: dict[str, Any], index: int) -> dict[str, Any]:
    cross_asset = features.get("cross_asset", {})
    return {
        "btc_1h": _trend_snapshot(cross_asset.get("btc_1h", {}), index),
        "btc_4h": _trend_snapshot(cross_asset.get("btc_4h", {}), index),
        "eth_1h": _trend_snapshot(cross_asset.get("eth_1h", {}), index),
        "eth_4h": _trend_snapshot(cross_asset.get("eth_4h", {}), index),
        "btc_momentum_24h": _list_value(cross_asset.get("btc_momentum_24h", []), index, 0.0),
        "eth_momentum_24h": _list_value(cross_asset.get("eth_momentum_24h", []), index, 0.0),
        "btc_drawdown_24h": _list_value(cross_asset.get("btc_drawdown_24h", []), index, 0.0),
        "data_available": _list_value(cross_asset.get("data_available", []), index, False),
        "btc_data_available": _list_value(cross_asset.get("btc_data_available", []), index, False),
        "eth_data_available": _list_value(cross_asset.get("eth_data_available", []), index, False),
    }


def _trend_snapshot(context: dict[str, list[Any]], index: int) -> dict[str, Any]:
    return {
        "close": _list_value(context.get("close", []), index, None),
        "ema20": _list_value(context.get("ema20", []), index, None),
        "trend_up": _list_value(context.get("trend_up", []), index, None),
    }


def _btc_eth_weak(features: dict[str, Any], index: int) -> bool | None:
    cross_asset = features.get("cross_asset", {})
    flags = [
        _list_value(cross_asset.get("btc_1h_trend_up", []), index, None),
        _list_value(cross_asset.get("btc_4h_trend_up", []), index, None),
        _list_value(cross_asset.get("eth_1h_trend_up", []), index, None),
        _list_value(cross_asset.get("eth_4h_trend_up", []), index, None),
    ]
    observed = [flag for flag in flags if flag is not None]
    if not observed:
        return None
    return not any(bool(flag) for flag in observed)


def _timeframe_context(rows: list[FeatureRow]) -> dict[str, dict[str, list[Decimal]]]:
    return {
        timeframe: _forward_closed_context(rows, interval_ms)
        for timeframe, interval_ms in TIMEFRAME_MS.items()
        if timeframe != "5m"
    }


def _forward_closed_context(rows: list[FeatureRow], interval_ms: int) -> dict[str, list[Decimal]]:
    completed = _aggregate_rows(rows, interval_ms)
    agg_closes = [row.close for row in completed]
    agg_ema20 = ema(agg_closes, 20)
    agg_ema50 = ema(agg_closes, 50)
    agg_ema200 = ema(agg_closes, 200)
    close_by_start = {row.ts_ms: row.close for row in completed}
    ema20_by_start = {row.ts_ms: agg_ema20[index] for index, row in enumerate(completed)}
    ema50_by_start = {row.ts_ms: agg_ema50[index] for index, row in enumerate(completed)}
    ema200_by_start = {row.ts_ms: agg_ema200[index] for index, row in enumerate(completed)}
    output = {"close": [], "ema20": [], "ema50": [], "ema200": []}
    last_close = rows[0].close if rows else Decimal("0")
    last_ema20 = last_close
    last_ema50 = last_close
    last_ema200 = last_close
    for row in rows:
        completed_start = ((row.ts_ms // interval_ms) * interval_ms) - interval_ms
        if completed_start in close_by_start:
            last_close = close_by_start[completed_start]
            last_ema20 = ema20_by_start[completed_start]
            last_ema50 = ema50_by_start[completed_start]
            last_ema200 = ema200_by_start[completed_start]
        output["close"].append(last_close)
        output["ema20"].append(last_ema20)
        output["ema50"].append(last_ema50)
        output["ema200"].append(last_ema200)
    return output


def _aggregate_rows(rows: list[FeatureRow], interval_ms: int) -> list[FeatureRow]:
    grouped: dict[int, list[FeatureRow]] = {}
    for row in rows:
        grouped.setdefault((row.ts_ms // interval_ms) * interval_ms, []).append(row)
    aggregated: list[FeatureRow] = []
    for start, group in sorted(grouped.items()):
        aggregated.append(
            FeatureRow(
                ts_ms=start,
                asset=group[0].asset,
                open=group[0].open,
                high=max(row.high for row in group),
                low=min(row.low for row in group),
                close=group[-1].close,
                volume=sum((row.volume for row in group), Decimal("0")),
            )
        )
    return aggregated


def _row(candle: Any) -> FeatureRow:
    return FeatureRow(
        ts_ms=int(_get(candle, "open_ts_ms", _get(candle, "ts_ms", 0))),
        asset=str(_get(candle, "asset", "HYPE")),
        open=_decimal(_get(candle, "o", _get(candle, "open", 0))),
        high=_decimal(_get(candle, "h", _get(candle, "high", 0))),
        low=_decimal(_get(candle, "l", _get(candle, "low", 0))),
        close=_decimal(_get(candle, "c", _get(candle, "close", 0))),
        volume=_decimal(_get(candle, "v", _get(candle, "volume", 0))),
    )


def _list_value(values: list[Any], index: int, default: Any) -> Any:
    if not values:
        return default
    bounded = min(max(index, 0), len(values) - 1)
    return values[bounded]


def _get(source: Any, key: str, default: Any) -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _nested_cfg(cfg: Any, path: tuple[str, ...], default: Any) -> Any:
    current = cfg
    for part in path:
        if isinstance(current, dict):
            current = current.get(part, default)
        else:
            current = getattr(current, part, default)
        if current is default:
            return default
    return current


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))
