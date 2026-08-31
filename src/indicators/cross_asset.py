"""BTC/ETH trend context aligned to HYPE execution bars."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .ema import ema

INTERVAL_MS = {
    "1h": 60 * 60 * 1000,
    "4h": 4 * 60 * 60 * 1000,
}
CROSS_ASSET_LOOKBACK_MS = 14 * 24 * 60 * 60 * 1000


@dataclass(frozen=True)
class _Row:
    ts_ms: int
    close: Decimal


def build_cross_asset_context(
    execution_rows: list[Any],
    *,
    btc_candles: Any | None = None,
    eth_candles: Any | None = None,
) -> dict[str, Any]:
    """Build closed-candle BTC/ETH 1h and 4h trend context for each execution row."""

    length = len(execution_rows)
    btc = _asset_context(execution_rows, btc_candles, length)
    eth = _asset_context(execution_rows, eth_candles, length)
    btc_available = _any_available(btc)
    eth_available = _any_available(eth)
    return {
        "btc_1h": btc["1h"],
        "btc_4h": btc["4h"],
        "eth_1h": eth["1h"],
        "eth_4h": eth["4h"],
        "btc_1h_trend_up": btc["1h"]["trend_up"],
        "btc_4h_trend_up": btc["4h"]["trend_up"],
        "eth_1h_trend_up": eth["1h"]["trend_up"],
        "eth_4h_trend_up": eth["4h"]["trend_up"],
        "btc_trend_up": _combined_trend(btc["1h"]["trend_up"], btc["4h"]["trend_up"]),
        "eth_trend_up": _combined_trend(eth["1h"]["trend_up"], eth["4h"]["trend_up"]),
        "btc_momentum_24h": btc["1h"]["momentum_24h"],
        "eth_momentum_24h": eth["1h"]["momentum_24h"],
        "btc_drawdown_24h": btc["1h"]["drawdown_24h"],
        "data_available": [btc_available[index] or eth_available[index] for index in range(length)],
        "btc_data_available": btc_available,
        "eth_data_available": eth_available,
    }


def _asset_context(execution_rows: list[Any], candles: Any | None, length: int) -> dict[str, dict[str, list[Any]]]:
    grouped = _group_by_interval(candles)
    return {
        interval: _closed_context(execution_rows, grouped.get(interval, []), INTERVAL_MS[interval], length)
        for interval in ("1h", "4h")
    }


def _closed_context(
    execution_rows: list[Any],
    candles: list[_Row],
    interval_ms: int,
    length: int,
) -> dict[str, list[Any]]:
    if not execution_rows or not candles:
        return _empty_context(length)

    closes = [row.close for row in candles]
    ema20 = ema(closes, 20)
    momentum = _momentum_24h(candles)
    drawdown = _drawdown_24h(candles)
    output = {"close": [], "ema20": [], "trend_up": [], "momentum_24h": [], "drawdown_24h": []}
    pointer = -1
    for execution_row in execution_rows:
        ts_ms = int(_get(execution_row, "ts_ms", _get(execution_row, "open_ts_ms", 0)))
        completed_start = ((ts_ms // interval_ms) * interval_ms) - interval_ms
        while pointer + 1 < len(candles) and candles[pointer + 1].ts_ms <= completed_start:
            pointer += 1

        if pointer < 0:
            output["close"].append(None)
            output["ema20"].append(None)
            output["trend_up"].append(None)
            output["momentum_24h"].append(0.0)
            output["drawdown_24h"].append(0.0)
            continue

        close = candles[pointer].close
        average = ema20[pointer]
        output["close"].append(close)
        output["ema20"].append(average)
        output["trend_up"].append(close >= average)
        output["momentum_24h"].append(momentum[pointer])
        output["drawdown_24h"].append(drawdown[pointer])
    return output


def _group_by_interval(candles: Any | None) -> dict[str, list[_Row]]:
    grouped: dict[str, list[_Row]] = {"1h": [], "4h": []}
    for candle in candles or []:
        interval = str(_get(candle, "interval", ""))
        if interval not in grouped:
            continue
        try:
            ts_ms = int(_get(candle, "open_ts_ms", _get(candle, "ts_ms", 0)))
            close = _decimal(_get(candle, "c", _get(candle, "close", 0)))
        except Exception:
            continue
        if close <= 0:
            continue
        grouped[interval].append(_Row(ts_ms=ts_ms, close=close))
    for interval in grouped:
        grouped[interval] = sorted(grouped[interval], key=lambda row: row.ts_ms)
    return grouped


def _momentum_24h(candles: list[_Row]) -> list[float]:
    values: list[float] = []
    for index, row in enumerate(candles):
        prior = candles[max(0, index - 24)].close
        values.append(0.0 if prior <= 0 else float((row.close / prior) - Decimal("1")))
    return values


def _drawdown_24h(candles: list[_Row]) -> list[float]:
    values: list[float] = []
    for index, row in enumerate(candles):
        window = candles[max(0, index - 23) : index + 1]
        high = max((item.close for item in window), default=row.close)
        values.append(0.0 if high <= 0 else float((row.close / high) - Decimal("1")))
    return values


def _combined_trend(one_hour: list[Any], four_hour: list[Any]) -> list[bool | None]:
    combined: list[bool | None] = []
    for one, four in zip(one_hour, four_hour, strict=False):
        if one is None and four is None:
            combined.append(None)
        elif one is None:
            combined.append(bool(four))
        elif four is None:
            combined.append(bool(one))
        else:
            combined.append(bool(one) and bool(four))
    return combined


def _any_available(context: dict[str, dict[str, list[Any]]]) -> list[bool]:
    one_hour = context["1h"]["trend_up"]
    four_hour = context["4h"]["trend_up"]
    return [one is not None or four is not None for one, four in zip(one_hour, four_hour, strict=False)]


def _empty_context(length: int) -> dict[str, list[Any]]:
    return {
        "close": [None] * length,
        "ema20": [None] * length,
        "trend_up": [None] * length,
        "momentum_24h": [0.0] * length,
        "drawdown_24h": [0.0] * length,
    }


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _get(source: Any, key: str, default: Any) -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)
