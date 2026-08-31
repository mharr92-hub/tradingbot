"""Integration tests for the offline backtest pipeline."""
from __future__ import annotations

from decimal import Decimal

from src.backtest.costs import CostsConfig
from src.backtest.engine import Backtest, BacktestDataError
from src.backtest.walk_forward import WalkForward
from src.data.store import Store, initialize_database
from src.exchange.market_data import Candle


START_MS = 1_700_000_000_000
FIVE_MIN_MS = 5 * 60 * 1000


def seed_candles(db_path, count: int = 120) -> None:
    initialize_database(db_path)
    rows: list[Candle] = []
    price = Decimal("100")
    for index in range(count):
        if index > 24:
            price += Decimal("0.04")
        if index in (36, 60, 84):
            price += Decimal("0.9")
        if 96 < index < 108:
            price -= Decimal("0.08")
        volume = Decimal("1000") if index < 30 else Decimal("2600")
        rows.append(
            Candle(
                asset="HYPE",
                interval="5m",
                open_ts_ms=START_MS + index * FIVE_MIN_MS,
                o=price - Decimal("0.05"),
                h=price + Decimal("0.14"),
                l=price - Decimal("0.14"),
                c=price,
                v=volume,
            )
        )
    with Store(db_path) as store:
        store.insert_candles(rows)


def test_backtest_pipeline_loads_sqlite_and_reports_metrics(tmp_path) -> None:
    db_path = tmp_path / "hype.db"
    seed_candles(db_path)

    result = Backtest("config/strategy.yaml").run(
        db_path,
        START_MS,
        START_MS + 119 * FIVE_MIN_MS,
        CostsConfig(taker_fee_bps=1, base_slippage_bps=1, spread_bps=1, funding_enabled=False),
    )

    assert result.message == "ok"
    assert result.timeframe_stack["execution"] == "5m"
    assert result.timeframe_stack["confirmation"] == "15m"
    assert result.metrics["trade_count"] >= 0
    assert "profit_factor" in result.metrics
    assert "long_pf" in result.metrics
    assert "short_pf" in result.metrics
    assert isinstance(result.metrics["regime_pf"], dict)


def test_backtest_insufficient_data_clear_message(tmp_path) -> None:
    db_path = tmp_path / "hype.db"
    seed_candles(db_path, count=10)

    try:
        Backtest("config/strategy.yaml").run(db_path, START_MS, START_MS + 9 * FIVE_MIN_MS, CostsConfig())
    except BacktestDataError as exc:
        assert "insufficient historical candles" in str(exc)
    else:
        raise AssertionError("BacktestDataError expected")


def test_walk_forward_reports_oos_without_lookahead(tmp_path) -> None:
    db_path = tmp_path / "hype.db"
    seed_candles(db_path, count=260)
    end_ms = START_MS + 259 * FIVE_MIN_MS

    report = WalkForward(
        {"cfg_path": "config/strategy.yaml", "costs": {"funding_enabled": False}, "step_months": 0.01}
    ).run(
        db_path,
        START_MS,
        end_ms,
        train_months=0.01,
        test_months=0.01,
    )

    assert report.oos_metrics
    assert report.oos_metrics[0]["window_start_ms"] > report.is_metrics[0]["window_end_ms"]
    assert "profit_factor" in report.oos_metrics[0]
