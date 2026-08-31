"""In-repo paper fixtures for V2 gate evaluation. Not historical fills."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

START = 1_700_000_000_000


def v2_long_snap(asset: str = "BTC", **overrides: Any) -> dict[str, Any]:
    snap: dict[str, Any] = {
        "asset": asset,
        "timestamp": START + 6,
        "price": Decimal("105"),
        "atr": Decimal("1.5"),
        "h1_ema20": Decimal("100"),
        "h1_ema50": Decimal("95"),
        "btc_trend_4h_up": True,
        "btc_trend_1h_up": True,
        "trend_4h_up": True,
        "trend_1h_up": True,
        "squeeze_released_up": True,
        "rel_volume": 1.5,
        "spread_bps": 2,
        "slippage_est_bps": 5,
        "funding": Decimal("0.0001"),
        "run_pct_5m": 0.01,
        "confirmation_15m": {
            "close": 104,
            "ema20": 100,
            "aligned_up": True,
            "rejecting_breakout": False,
            "rel_volume": 1.2,
        },
        "liq_notional": Decimal("2500000"),
        "liq_percentile": 97.0,
        "liq_z_score": 2.4,
        "liq_side": "long",
        "liq_location": "swing_low",
        "last_swing_low": Decimal("100"),
        "absorption_reclaim": True,
        "liquidation_flip": True,
        "liq_significant": True,
        "htf_ts": START,
        "liq_ts": START + 1,
        "reclaim_ts": START + 2,
        "c1_ts": START + 3,
        "c2_ts": START + 4,
        "rr_ts": START + 5,
        "stop_loss": Decimal("100"),
        "entry_prices": [Decimal("105"), Decimal("104"), Decimal("103")],
        "tp1": Decimal("115"),
        "tp2": Decimal("125"),
        "tp3": Decimal("145"),
        "volume_usd": Decimal("5000000"),
        "oi": Decimal("8000000"),
        "top5_depth": Decimal("200000"),
    }
    snap.update(overrides)
    return snap


def v2_short_snap(asset: str = "SOL", **overrides: Any) -> dict[str, Any]:
    snap: dict[str, Any] = {
        "asset": asset,
        "timestamp": START + 7,
        "price": Decimal("90"),
        "atr": Decimal("1.2"),
        "h1_ema20": Decimal("95"),
        "h1_ema50": Decimal("100"),
        "btc_regime": "BTC_DOWN",
        "btc_trend_4h_up": False,
        "btc_trend_1h_up": False,
        "trend_4h_up": False,
        "trend_1h_up": False,
        "oi_rising": True,
        "oi_elevated": True,
        "oi_percentile": 80.0,
        "funding": Decimal("0.0002"),
        "funding_percentile": 80.0,
        "bearish_structure": True,
        "failed_1h_structure": True,
        "rel_volume": 2.0,
        "spread_bps": 2,
        "slippage_est_bps": 5,
        "squeeze_into_resistance": True,
        "short_squeeze": True,
        "exhaustion_rejection": True,
        "rejection": True,
        "failed_to_hold": True,
        "confirmation_15m": {
            "close": 89,
            "ema20": 92,
            "aligned_down": True,
            "confirms_breakdown": True,
            "rel_volume": 1.5,
        },
        "liq_notional": Decimal("1800000"),
        "liq_percentile": 96.0,
        "liq_z_score": 2.1,
        "liq_side": "short",
        "liq_location": "swing_high",
        "last_swing_high": Decimal("96"),
        "liquidation_flip": True,
        "liq_significant": True,
        "htf_ts": START,
        "squeeze_ts": START + 1,
        "liq_ts": START + 2,
        "reject_ts": START + 3,
        "c1_ts": START + 4,
        "c2_ts": START + 5,
        "rr_ts": START + 6,
        "stop_loss": Decimal("96"),
        "entry_prices": [Decimal("90"), Decimal("91"), Decimal("92")],
        "tp1": Decimal("80"),
        "tp2": Decimal("70"),
        "tp3": Decimal("55"),
        "volume_usd": Decimal("4000000"),
        "oi": Decimal("6000000"),
        "oi_usd": Decimal("6000000"),
        "top5_depth": Decimal("150000"),
        "rs_percentile_vs_btc": 8.0,
        "notional_volume": Decimal("4000000"),
    }
    snap.update(overrides)
    return snap


def missing_5m(snap: dict[str, Any]) -> dict[str, Any]:
    """Strip 5m fields. Default stack must still trade; ``v2_5m`` must reject."""

    out = dict(snap)
    out["five_m_available"] = False
    out["c2_ts"] = None
    out["squeeze_released_up"] = False
    out["squeeze_released"] = False
    out["execution_5m"] = False
    out["run_pct_5m"] = None
    return out


def rejection_battery() -> list[tuple[str, str, dict[str, Any]]]:
    """Labeled fixture cases for a rejection-reason histogram. Not a backtest."""

    return [
        ("BTC_LONG", "BTC_LONG", v2_long_snap("BTC")),
        ("HYPE_LONG", "HYPE_LONG", v2_long_snap("HYPE")),
        ("ALT_SHORT", "ALT_SHORT", v2_short_snap("SOL")),
        ("ETH_LONG", "BTC_LONG", v2_long_snap("ETH")),
        ("ETH_SHORT", "ALT_SHORT", v2_short_snap("ETH")),
        ("BTC_SHORT", "ALT_SHORT", {**v2_short_snap("BTC"), "asset": "BTC"}),
        ("HYPE_SHORT", "ALT_SHORT", {**v2_short_snap("HYPE"), "asset": "HYPE"}),
        ("ALT_LONG", "BTC_LONG", v2_long_snap("SOL")),
        (
            "NO_HTF",
            "BTC_LONG",
            v2_long_snap("BTC", btc_trend_4h_up=False, trend_4h_up=False, btc_trend_1h_up=True, trend_1h_up=True),
        ),
        (
            "C1_FAIL",
            "BTC_LONG",
            v2_long_snap(
                "BTC",
                confirmation_15m={"aligned_up": False, "close": 90, "ema20": 100, "rel_volume": 0.2},
            ),
        ),
        (
            "NO_FLIP",
            "BTC_LONG",
            v2_long_snap("BTC", liquidation_flip=False, absorption_reclaim=False, liq_location=None),
        ),
        (
            "HUGE_LIQ_NO_RECLAIM",
            "BTC_LONG",
            v2_long_snap(
                "BTC",
                liq_percentile=99.9,
                liq_notional=Decimal("50000000"),
                liq_significant=True,
                absorption_reclaim=False,
                liquidation_flip=False,
            ),
        ),
        (
            "LOW_RR",
            "BTC_LONG",
            v2_long_snap("BTC", tp1=Decimal("105.5"), tp2=Decimal("106"), tp3=Decimal("106.5")),
        ),
        ("NO_SL", "BTC_LONG", v2_long_snap("BTC", stop_loss=None, last_swing_low=None)),
        ("SL_WIDEN", "BTC_LONG", v2_long_snap("BTC", current_stop=Decimal("101"), stop_loss=Decimal("100"))),
        ("STALE_LIQ", "BTC_LONG", v2_long_snap("BTC", liq_ts=1, timestamp=10**15)),
        ("MARTINGALE", "BTC_LONG", v2_long_snap("BTC", martingale=True)),
        ("REVENGE", "BTC_LONG", v2_long_snap("BTC", revenge_sizing=True)),
        ("LIQ_AS_ZERO", "BTC_LONG", v2_long_snap("BTC", liq_missing_as_zero=True)),
        ("OUT_OF_ORDER", "BTC_LONG", v2_long_snap("BTC", liq_ts=START + 5, c1_ts=START + 1)),
    ]
