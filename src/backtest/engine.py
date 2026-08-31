"""Offline backtest engine using existing strategy, risk, and execution planners."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from ..data.store import DEFAULT_DB_PATH
from ..exchange.market_data import Candle
from ..execution.engine import Engine, ExecutionRejected, RiskDecision
from ..risk.sizing import atr_position_size
from ..signals.long_signal import LongSignal
from ..signals.short_signal import ShortSignal
from .costs import CostsConfig, net_pnl_after_costs, slippage_model
from .vbt_signals import build_features, classify_series, long_signal_series, short_signal_series, signal_snapshot

FIVE_MIN_MS = 5 * 60 * 1000
MIN_CANDLES = 60
MACRO_LOOKBACK_MS = 14 * 24 * 60 * 60 * 1000


class BacktestDataError(ValueError):
    """Raised when the offline data window is not usable."""


@dataclass(frozen=True)
class BacktestTrade:
    """One simulated closed trade."""

    asset: str
    side: str
    regime: str
    entry_ts_ms: int
    exit_ts_ms: int
    entry_price: Decimal
    exit_price: Decimal
    size: Decimal
    net_pnl: Decimal
    costs: Decimal
    r_multiple: float
    exit_reason: str


@dataclass(frozen=True)
class BacktestResult:
    """Output of a single offline backtest run."""

    portfolio: Any
    metrics: dict[str, Any]
    metrics_by_regime: dict[str, dict[str, Any]]
    metrics_by_side: dict[str, dict[str, Any]]
    is_oos_split: tuple[dict[str, Any], dict[str, Any]] | None
    trades: list[BacktestTrade]
    timeframe_stack: dict[str, str]
    message: str


class Backtest:
    """Offline runner. No exchange connectivity and no order placement."""

    def __init__(self, cfg_path: Path | str | None = None) -> None:
        self.cfg_path = Path("config/strategy.yaml") if cfg_path is None else Path(cfg_path)
        self.cfg = _load_yaml(self.cfg_path)

    def run(
        self,
        db_path: Path | str = DEFAULT_DB_PATH,
        start_ms: int = 0,
        end_ms: int = 2**63 - 1,
        costs: CostsConfig | None = None,
    ) -> BacktestResult:
        """Run one offline backtest over historical SQLite candles."""

        costs = costs or CostsConfig()
        candles = _load_candles(Path(db_path), _asset(self.cfg), _entry_tf(self.cfg), start_ms, end_ms)
        if len(candles) < MIN_CANDLES:
            raise BacktestDataError(
                f"insufficient historical candles: need at least {MIN_CANDLES}, got {len(candles)}"
            )

        btc_candles = _load_candles_for_intervals(Path(db_path), "BTC", ("1h", "4h"), start_ms - MACRO_LOOKBACK_MS, end_ms)
        eth_candles = _load_candles_for_intervals(Path(db_path), "ETH", ("1h", "4h"), start_ms - MACRO_LOOKBACK_MS, end_ms)
        features = build_features(candles, self.cfg, btc_candles=btc_candles, eth_candles=eth_candles)
        regimes = classify_series(features, self.cfg)
        long_entries, long_exits = long_signal_series(features, regimes, self.cfg)
        short_entries, short_exits = short_signal_series(features, regimes, self.cfg)
        funding = _load_funding(Path(db_path), _asset(self.cfg), start_ms, end_ms)
        trades = self._simulate(
            features=features,
            regimes=regimes,
            long_entries=long_entries,
            long_exits=long_exits,
            short_entries=short_entries,
            short_exits=short_exits,
            costs=costs,
            funding=funding,
        )
        metrics = compute_metrics(trades)
        return BacktestResult(
            portfolio=None,
            metrics=metrics,
            metrics_by_regime=_group_metrics(trades, "regime"),
            metrics_by_side=_group_metrics(trades, "side"),
            is_oos_split=None,
            trades=trades,
            timeframe_stack=dict(features["timeframe_stack"]),
            message="ok",
        )

    def compare_configs(
        self,
        configs: list[Path],
        db_path: Path,
        start_ms: int,
        end_ms: int,
        costs: CostsConfig,
    ) -> dict[str, BacktestResult]:
        """Run multiple config files over the same offline window."""

        results: dict[str, BacktestResult] = {}
        for path in configs:
            results[path.stem] = Backtest(path).run(db_path, start_ms, end_ms, costs)
        return results

    def _simulate(
        self,
        *,
        features: dict[str, Any],
        regimes: list[str],
        long_entries: list[bool],
        long_exits: list[bool],
        short_entries: list[bool],
        short_exits: list[bool],
        costs: CostsConfig,
        funding: list[tuple[int, Decimal]],
    ) -> list[BacktestTrade]:
        equity = Decimal(str(_nested_cfg(self.cfg, ("backtest", "starting_equity"), 10_000)))
        trades: list[BacktestTrade] = []
        open_trade: dict[str, Any] | None = None
        planner = Engine(cfg=self.cfg)

        for index in range(1, len(features["close"])):
            if open_trade is not None:
                exit_price, exit_reason = _maybe_exit(open_trade, features, index, long_exits, short_exits)
                if exit_price is not None:
                    trade = _close_trade(open_trade, features, index, exit_price, exit_reason, costs, funding)
                    trades.append(trade)
                    equity += trade.net_pnl
                    open_trade = None
                continue

            atr_value = features["atr"][index]
            if atr_value <= 0:
                continue
            side = "long" if long_entries[index] else "short" if short_entries[index] else None
            if side is None:
                continue

            snap = signal_snapshot(features, index, side=side)
            regime = regimes[index]
            signal = LongSignal(self.cfg).check(snap, regime) if side == "long" else ShortSignal(self.cfg).check(snap, regime)
            if not signal.fire:
                continue

            sizing = atr_position_size(
                equity=max(equity, Decimal("100")),
                entry_price=features["close"][index],
                atr=atr_value,
                atr_stop_mult=Decimal(str(signal.proposed_stop_atr_mult)),
                regime=regime,
                side=side,
                profit_factor=None,
                macro_event=signal.size_reduction_required,
                crash_mode=signal.crash_short,
            )
            if sizing.size <= 0:
                continue

            risk = RiskDecision(
                approved=True,
                proposed_size=sizing.size,
                entry_price=features["close"][index],
                atr=atr_value,
                reason=sizing.mode,
                snapshot={"risk_pct": sizing.risk_pct, "leverage_cap": sizing.leverage_cap},
            )
            try:
                plan = planner.build_plan(signal, risk, {"entry_price": features["close"][index], "atr": atr_value})
            except ExecutionRejected:
                continue

            open_trade = {
                "asset": plan.asset,
                "side": side,
                "regime": regime,
                "entry_ts_ms": features["ts_ms"][index],
                "entry_price": features["close"][index],
                "size": plan.proposed_size,
                "stop": plan.stop_loss.trigger_price,
                "tp": plan.take_profit_plan[0].trigger_price if plan.take_profit_plan else None,
                "risk_amount": sizing.risk_amount,
                "rel_volume": features["rel_volume"][index],
            }

        if open_trade is not None:
            last_index = len(features["close"]) - 1
            trades.append(_close_trade(open_trade, features, last_index, features["close"][last_index], "end_of_window", costs, funding))
        return trades


def compute_metrics(trades: list[BacktestTrade]) -> dict[str, Any]:
    """Compute PF, win rate, expectancy, drawdown, and side/regime PF inputs."""

    wins = [trade.net_pnl for trade in trades if trade.net_pnl > 0]
    losses = [trade.net_pnl for trade in trades if trade.net_pnl < 0]
    gross_profit = sum(wins, Decimal("0"))
    gross_loss = abs(sum(losses, Decimal("0")))
    trade_count = len(trades)
    equity = Decimal("10000")
    peak = equity
    max_dd = Decimal("0")
    for trade in trades:
        equity += trade.net_pnl
        peak = max(peak, equity)
        if peak > 0:
            max_dd = max(max_dd, (peak - equity) / peak)

    return {
        "profit_factor": _profit_factor(wins, losses),
        "win_rate": 0.0 if trade_count == 0 else len(wins) / trade_count,
        "average_win": float(gross_profit / Decimal(len(wins))) if wins else 0.0,
        "average_loss": float(sum(losses, Decimal("0")) / Decimal(len(losses))) if losses else 0.0,
        "expectancy": float(sum((trade.net_pnl for trade in trades), Decimal("0")) / Decimal(trade_count)) if trades else 0.0,
        "max_drawdown": float(max_dd),
        "trade_count": trade_count,
        "long_pf": _profit_factor([t.net_pnl for t in trades if t.side == "long" and t.net_pnl > 0], [t.net_pnl for t in trades if t.side == "long" and t.net_pnl < 0]),
        "short_pf": _profit_factor([t.net_pnl for t in trades if t.side == "short" and t.net_pnl > 0], [t.net_pnl for t in trades if t.side == "short" and t.net_pnl < 0]),
        "regime_pf": {regime: values["profit_factor"] for regime, values in _group_metrics(trades, "regime").items()},
    }


def _maybe_exit(
    open_trade: dict[str, Any],
    features: dict[str, Any],
    index: int,
    long_exits: list[bool],
    short_exits: list[bool],
) -> tuple[Decimal | None, str]:
    side = open_trade["side"]
    high = features["high"][index]
    low = features["low"][index]
    close = features["close"][index]
    stop = open_trade["stop"]
    tp = open_trade["tp"]
    if side == "long":
        if low <= stop:
            return stop, "stop_loss"
        if tp is not None and high >= tp:
            return tp, "take_profit"
        if long_exits[index]:
            return close, "signal_exit"
    else:
        if high >= stop:
            return stop, "stop_loss"
        if tp is not None and low <= tp:
            return tp, "take_profit"
        if short_exits[index]:
            return close, "signal_exit"
    return None, ""


def _close_trade(
    open_trade: dict[str, Any],
    features: dict[str, Any],
    index: int,
    exit_price: Decimal,
    exit_reason: str,
    costs: CostsConfig,
    funding: list[tuple[int, Decimal]],
) -> BacktestTrade:
    entry_ts = int(open_trade["entry_ts_ms"])
    exit_ts = int(features["ts_ms"][index])
    holding_hours = max(0.0, (exit_ts - entry_ts) / 3_600_000)
    entry_price = open_trade["entry_price"]
    size = open_trade["size"]
    slippage_bps = slippage_model(
        {
            "size": size * entry_price,
            "volatility_relative": float(open_trade.get("rel_volume") or 1),
        },
        costs,
    )
    net, cost_breakdown = net_pnl_after_costs(
        side=open_trade["side"],
        entry_price=entry_price,
        exit_price=exit_price,
        size=size,
        costs=costs,
        holding_hours=holding_hours,
        funding_rate=_funding_at(funding, exit_ts),
        slippage_bps=slippage_bps,
    )
    risk_amount = open_trade["risk_amount"]
    r_multiple = float(net / risk_amount) if risk_amount else 0.0
    return BacktestTrade(
        asset=open_trade["asset"],
        side=open_trade["side"],
        regime=open_trade["regime"],
        entry_ts_ms=entry_ts,
        exit_ts_ms=exit_ts,
        entry_price=entry_price,
        exit_price=exit_price,
        size=size,
        net_pnl=net,
        costs=cost_breakdown.total,
        r_multiple=r_multiple,
        exit_reason=exit_reason,
    )


def _group_metrics(trades: list[BacktestTrade], field: str) -> dict[str, dict[str, Any]]:
    groups: dict[str, list[BacktestTrade]] = {}
    for trade in trades:
        groups.setdefault(str(getattr(trade, field)), []).append(trade)
    return {key: _basic_metrics(value) for key, value in groups.items()}


def _basic_metrics(trades: list[BacktestTrade]) -> dict[str, Any]:
    wins = [trade.net_pnl for trade in trades if trade.net_pnl > 0]
    losses = [trade.net_pnl for trade in trades if trade.net_pnl < 0]
    return {
        "profit_factor": _profit_factor(wins, losses),
        "trade_count": len(trades),
        "win_rate": 0.0 if not trades else len(wins) / len(trades),
    }


def _profit_factor(wins: list[Decimal], losses: list[Decimal]) -> float:
    gross_profit = sum(wins, Decimal("0"))
    gross_loss = abs(sum(losses, Decimal("0")))
    if gross_loss == 0:
        return float("inf") if gross_profit > 0 else 0.0
    return float(gross_profit / gross_loss)


def _load_candles(db_path: Path, asset: str, interval: str, start_ms: int, end_ms: int) -> list[Candle]:
    if not db_path.exists():
        raise BacktestDataError(f"database file does not exist: {db_path}")
    try:
        with sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT asset, interval, open_ts_ms, o, h, l, c, v FROM candles "
                "WHERE asset = ? AND interval = ? AND open_ts_ms BETWEEN ? AND ? "
                "ORDER BY open_ts_ms ASC",
                (asset, interval, start_ms, end_ms),
            ).fetchall()
    except sqlite3.Error as exc:
        raise BacktestDataError(f"could not load historical candles: {exc}") from exc
    return [
        Candle(
            asset=str(row["asset"]),
            interval=row["interval"],
            open_ts_ms=int(row["open_ts_ms"]),
            o=Decimal(str(row["o"])),
            h=Decimal(str(row["h"])),
            l=Decimal(str(row["l"])),
            c=Decimal(str(row["c"])),
            v=Decimal(str(row["v"])),
        )
        for row in rows
    ]


def _load_candles_for_intervals(
    db_path: Path,
    asset: str,
    intervals: tuple[str, ...],
    start_ms: int,
    end_ms: int,
) -> list[Candle]:
    if not db_path.exists():
        return []
    placeholders = ", ".join("?" for _ in intervals)
    try:
        with sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT asset, interval, open_ts_ms, o, h, l, c, v FROM candles "
                f"WHERE asset = ? AND interval IN ({placeholders}) AND open_ts_ms BETWEEN ? AND ? "
                "ORDER BY open_ts_ms ASC",
                (asset, *intervals, start_ms, end_ms),
            ).fetchall()
    except sqlite3.Error:
        return []
    return [
        Candle(
            asset=str(row["asset"]),
            interval=row["interval"],
            open_ts_ms=int(row["open_ts_ms"]),
            o=Decimal(str(row["o"])),
            h=Decimal(str(row["h"])),
            l=Decimal(str(row["l"])),
            c=Decimal(str(row["c"])),
            v=Decimal(str(row["v"])),
        )
        for row in rows
    ]


def _load_funding(db_path: Path, asset: str, start_ms: int, end_ms: int) -> list[tuple[int, Decimal]]:
    try:
        with sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) as conn:
            rows = conn.execute(
                "SELECT ts_ms, rate FROM funding WHERE asset = ? AND ts_ms BETWEEN ? AND ? ORDER BY ts_ms ASC",
                (asset, start_ms, end_ms),
            ).fetchall()
    except sqlite3.Error:
        return []
    return [(int(row[0]), Decimal(str(row[1]))) for row in rows]


def _funding_at(funding: list[tuple[int, Decimal]], ts_ms: int) -> Decimal | None:
    current: Decimal | None = None
    for point_ts, rate in funding:
        if point_ts > ts_ms:
            break
        current = rate
    return current


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, dict) else {}


def _asset(cfg: dict[str, Any]) -> str:
    asset = str(cfg.get("asset", "HYPE")).upper()
    return asset.removesuffix("-PERP")


def _entry_tf(cfg: dict[str, Any]) -> str:
    return str(cfg.get("entry_tf", "5m"))


def _nested_cfg(cfg: dict[str, Any], path: tuple[str, ...], default: Any) -> Any:
    current: Any = cfg
    for part in path:
        if not isinstance(current, dict):
            return default
        current = current.get(part, default)
    return current
