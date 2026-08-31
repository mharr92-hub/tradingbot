"""Hard BTC 4h/1h regime filter.

This is NOT the HYPE 4h composite reused as BTC, and it is not a score that
can be outvoted by squeeze/buyback weights. Missing BTC data fails closed
to UNKNOWN (treated as flat / no new risk).

Existing module status:
- ``src.indicators.cross_asset`` EXISTS and supplies real BTC 1h/4h EMA trend.
- ``src.indicators.regime.classify`` uses BTC as a 30% composite weight only.
  Historical backtests recorded 0 entries rejected by a BTC hard gate.
- This module is the hard gate: UP / CHOP / DOWN / UNKNOWN.
"""

from __future__ import annotations

from enum import Enum
from typing import Any


class BtcRegime(str, Enum):
    """Coarse BTC regime used by the permission matrix and research books."""

    UP = "BTC_UP"
    CHOP = "BTC_CHOP"
    DOWN = "BTC_DOWN"
    UNKNOWN = "BTC_UNKNOWN"


def classify_btc_regime(
    btc_4h_up: bool | None,
    btc_1h_up: bool | None = None,
) -> BtcRegime:
    """Classify from closed BTC 4h and 1h trend flags (close vs EMA20).

    Rules (frozen; no extra oscillators):
    - both 1h and 4h up → UP
    - 4h down → DOWN (systemic)
    - otherwise when any flag is known → CHOP
    - both missing → UNKNOWN (fail closed)
    """

    four = _optional_bool(btc_4h_up)
    one = _optional_bool(btc_1h_up)
    if four is None and one is None:
        return BtcRegime.UNKNOWN
    if four is True and one is True:
        return BtcRegime.UP
    if four is False:
        return BtcRegime.DOWN
    return BtcRegime.CHOP


def btc_regime_from_cross_asset(cross_asset: Any, index: int) -> BtcRegime:
    """Read aligned BTC trend series produced by ``build_cross_asset_context``."""

    four = _series_flag(cross_asset, "btc_4h_trend_up", index)
    one = _series_flag(cross_asset, "btc_1h_trend_up", index)
    available = _series_flag(cross_asset, "btc_data_available", index)
    if available is False:
        return BtcRegime.UNKNOWN
    return classify_btc_regime(four, one)


def _series_flag(source: Any, key: str, index: int) -> bool | None:
    if source is None:
        return None
    values = source.get(key) if isinstance(source, dict) else getattr(source, key, None)
    if not values:
        return None
    bounded = min(max(index, 0), len(values) - 1)
    return _optional_bool(values[bounded])


def _optional_bool(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)
