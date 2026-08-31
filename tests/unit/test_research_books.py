"""Research books + Python source-of-truth backtest."""

from __future__ import annotations

from decimal import Decimal

from src.backtest.books import BookBacktest
from src.backtest.costs import CostsConfig
from src.backtest.vbt_signals import build_features
from src.exchange.market_data import Candle
from src.research.books.btc_long import check_btc_long
from src.research.books.hype_long import check_hype_long
from src.research.books.rejected_generic import STATUS

FIVE_MIN_MS = 5 * 60 * 1000
HOUR_MS = 60 * 60 * 1000
FOUR_HOUR_MS = 4 * 60 * 60 * 1000
START = 1_700_000_000_000


def _long_snap(asset: str, **overrides):
    snap = {
        "asset": asset,
        "timestamp": START,
        "price": 105,
        "h1_ema20": 100,
        "h1_ema50": 95,
        "btc_trend_4h_up": True,
        "btc_trend_1h_up": True,
        "squeeze_released_up": True,
        "rel_volume": 1.5,
        "spread_bps": 2,
        "slippage_est_bps": 5,
        "funding": 0.0001,
        "run_pct_5m": 0.01,
        "confirmation_15m": {
            "close": 104,
            "ema20": 100,
            "aligned_up": True,
            "rejecting_breakout": False,
            "rel_volume": 1.2,
        },
    }
    snap.update(overrides)
    return snap


def _candles(asset: str, count: int = 200, interval: str = "5m", step: int = FIVE_MIN_MS) -> list[Candle]:
    rows: list[Candle] = []
    price = Decimal("100")
    for index in range(count):
        price += Decimal("0.05")
        if index % 25 == 0:
            price += Decimal("0.8")
        volume = Decimal("800") if index < 40 else Decimal("2500")
        rows.append(
            Candle(
                asset=asset,
                interval=interval,
                open_ts_ms=START + index * step,
                o=price - Decimal("0.04"),
                h=price + Decimal("0.15"),
                l=price - Decimal("0.15"),
                c=price,
                v=volume,
            )
        )
    return rows


def test_btc_long_fires_only_when_btc_up() -> None:
    fire = check_btc_long(_long_snap("BTC"), enabled=True)
    flat = check_btc_long(_long_snap("BTC", btc_trend_4h_up=False, btc_trend_1h_up=False), enabled=True)
    disabled = check_btc_long(_long_snap("BTC"), enabled=False)
    assert fire.fire
    assert fire.side == "long"
    assert not flat.fire
    assert flat.invalidation_reason in {
        "btc_regime_not_up",
        "long_books_require_btc_up",
        "btc_regime_flat_all_books",
    }
    assert not disabled.fire
    assert disabled.invalidation_reason == "book_not_enabled"


def test_hype_long_hard_gated_by_real_btc_regime() -> None:
    fire = check_hype_long(_long_snap("HYPE"), enabled=True)
    chop = check_hype_long(_long_snap("HYPE", btc_trend_4h_up=True, btc_trend_1h_up=False), enabled=True)
    assert fire.fire
    assert not chop.fire


def test_hype_book_never_shorts() -> None:
    decision = check_hype_long(_long_snap("HYPE"), enabled=True)
    assert decision.side != "short"


def test_quality_missing_blocks_book_entry() -> None:
    snap = _long_snap("BTC")
    del snap["spread_bps"]
    del snap["slippage_est_bps"]
    del snap["funding"]
    decision = check_btc_long(snap, enabled=True)
    assert not decision.fire
    assert decision.invalidation_reason == "MARKET_QUALITY_MISSING"


def test_rejected_generic_status_is_isolated() -> None:
    assert STATUS == "REJECTED_GENERIC"


def test_book_backtest_fail_closed_without_quality() -> None:
    hype = _candles("HYPE", 180)
    btc_1h = _candles("BTC", 80, interval="1h", step=HOUR_MS)
    btc_4h = _candles("BTC", 40, interval="4h", step=FOUR_HOUR_MS)
    features = build_features(hype, {"indicators": {"atr_period": 14}}, btc_candles=btc_1h + btc_4h)
    report = BookBacktest().run_features(
        "HYPE_LONG", features, costs=CostsConfig(funding_enabled=False), quality=None
    )
    assert report.enabled_by_default is False
    assert report.paper_only is True
    assert report.metrics["n"] == 0
    assert report.quality_blocked >= 0


def test_book_backtest_with_quality_fixture_reports_n_and_baselines() -> None:
    btc = _candles("BTC", 200)
    btc_1h = _candles("BTC", 90, interval="1h", step=HOUR_MS)
    btc_4h = _candles("BTC", 50, interval="4h", step=FOUR_HOUR_MS)
    features = build_features(btc, {"indicators": {"atr_period": 14}}, btc_candles=btc_1h + btc_4h)
    quality = {"spread_bps": Decimal("2"), "slippage_est_bps": Decimal("5"), "funding": Decimal("0.0001")}
    report = BookBacktest().run_features(
        "BTC_LONG", features, costs=CostsConfig(funding_enabled=False), quality=quality
    )
    assert "n" in report.metrics
    assert "profit_factor" in report.metrics
    assert "average_r" in report.metrics
    assert "max_drawdown" in report.metrics
    assert "sharpe" in report.metrics
    assert report.baselines["cash"]["n"] == 0
    assert "buy_and_hold" in report.baselines
    assert "random" in report.baselines
    assert report.oos_metrics["n"] >= 0


def test_alt_short_stub_without_universe_data(tmp_path) -> None:
    report = BookBacktest().run("ALT_SHORT", db_path=tmp_path / "missing.db")
    assert report.metrics["n"] == 0
    assert report.missing_data
    assert "no trades" in report.message.lower() or "missing" in report.message.lower()
