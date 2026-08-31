"""Unit test: verify core imports."""
from __future__ import annotations


def test_import_bot() -> None:
    """Verify bot module imports."""
    from src.bot import BotState, boot, connect_hl, sync_state, validate_env, warm_indicators

    assert BotState.BOOT is not None
    assert callable(boot)
    assert callable(connect_hl)
    assert callable(sync_state)
    assert callable(validate_env)
    assert callable(warm_indicators)


def test_import_cli() -> None:
    """Verify CLI module imports."""
    from src.cli import app

    assert app is not None


def test_import_exchange() -> None:
    """Verify exchange module imports."""
    from src.exchange import HyperliquidClient, OrderManager, Account, MarketData, make_cloid

    assert HyperliquidClient is not None
    assert OrderManager is not None
    assert Account is not None
    assert MarketData is not None
    assert callable(make_cloid)


def test_import_data() -> None:
    """Verify data module imports."""
    from src.data import Store

    assert Store is not None


def test_import_execution() -> None:
    """Verify execution module imports."""
    from src.execution import Engine, ReconcileReport

    assert Engine is not None
    assert ReconcileReport is not None


def test_import_indicators() -> None:
    """Verify indicators module imports."""
    from src.indicators import ATR, EMA

    assert ATR is not None
    assert EMA is not None


def test_import_signals() -> None:
    """Verify signals module imports."""
    from src.signals import LongSignal, ShortSignal

    assert LongSignal is not None
    assert ShortSignal is not None


def test_import_risk() -> None:
    """Verify risk module imports."""
    from src.risk import Circuit, RiskCaps, KillSwitch

    assert Circuit is not None
    assert RiskCaps is not None
    assert KillSwitch is not None


def test_import_journal() -> None:
    """Verify journal module imports."""
    from src.journal import TradeLog

    assert TradeLog is not None


def test_import_telemetry() -> None:
    """Verify telemetry module imports."""
    from src.telemetry import Alerts, Heartbeat

    assert Alerts is not None
    assert Heartbeat is not None
