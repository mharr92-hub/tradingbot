"""Walk-forward shell with isolated train/test windows and no lookahead."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any

from .costs import CostsConfig
from .engine import Backtest, BacktestDataError

DAY_MS = 24 * 60 * 60 * 1000
MONTH_MS = 30 * DAY_MS


@dataclass(frozen=True)
class WFReport:
    """Per-window IS + OOS metrics + overfit ratio."""

    is_metrics: list[dict[str, Any]]
    oos_metrics: list[dict[str, Any]]
    is_oos_pf_ratio: float
    oos_pf_median: float
    oos_dd_max: float


class WalkForward:
    """Rolling train/test evaluator. It reports OOS metrics only from test windows."""

    def __init__(self, cfg: Any) -> None:
        self.cfg = cfg
        self.cfg_path = Path(_cfg(cfg, "cfg_path", "config/strategy.yaml"))
        self.costs = _cfg(cfg, "costs", CostsConfig())
        if isinstance(self.costs, dict):
            self.costs = CostsConfig(**self.costs)

    def run(
        self,
        db_path: Path,
        start_ms: int,
        end_ms: int,
        train_months: int = 6,
        test_months: int = 1,
    ) -> WFReport:
        """Walk forward through history without sharing test data into train windows."""

        train_ms = int(train_months * MONTH_MS)
        test_ms = int(test_months * MONTH_MS)
        step_ms = int(float(_cfg(self.cfg, "step_months", test_months)) * MONTH_MS)
        if train_ms <= 0 or test_ms <= 0 or step_ms <= 0:
            raise ValueError("train, test, and step windows must be positive")

        is_metrics: list[dict[str, Any]] = []
        oos_metrics: list[dict[str, Any]] = []
        cursor = start_ms
        while cursor + train_ms + test_ms <= end_ms:
            train_start = cursor
            train_end = cursor + train_ms - 1
            test_start = train_end + 1
            test_end = test_start + test_ms - 1
            train_metrics = self._run_window(db_path, train_start, train_end)
            test_metrics = self._run_window(db_path, test_start, test_end)
            train_metrics.update({"window_start_ms": train_start, "window_end_ms": train_end})
            test_metrics.update({"window_start_ms": test_start, "window_end_ms": test_end, "oos": True})
            is_metrics.append(train_metrics)
            oos_metrics.append(test_metrics)
            cursor += step_ms

        if not oos_metrics:
            raise BacktestDataError("insufficient date range for walk-forward windows")

        ratios = []
        for train, test in zip(is_metrics, oos_metrics, strict=True):
            test_pf = float(test.get("profit_factor", 0.0) or 0.0)
            if test_pf > 0:
                ratios.append(float(train.get("profit_factor", 0.0) or 0.0) / test_pf)
        return WFReport(
            is_metrics=is_metrics,
            oos_metrics=oos_metrics,
            is_oos_pf_ratio=max(ratios) if ratios else 0.0,
            oos_pf_median=float(median([float(row.get("profit_factor", 0.0) or 0.0) for row in oos_metrics])),
            oos_dd_max=max(float(row.get("max_drawdown", 0.0) or 0.0) for row in oos_metrics),
        )

    def _run_window(self, db_path: Path, start_ms: int, end_ms: int) -> dict[str, Any]:
        try:
            return Backtest(self.cfg_path).run(db_path, start_ms, end_ms, self.costs).metrics
        except BacktestDataError as exc:
            return {
                "profit_factor": 0.0,
                "win_rate": 0.0,
                "average_win": 0.0,
                "average_loss": 0.0,
                "expectancy": 0.0,
                "max_drawdown": 0.0,
                "trade_count": 0,
                "message": str(exc),
            }


def _cfg(cfg: Any, key: str, default: Any) -> Any:
    if isinstance(cfg, dict):
        return cfg.get(key, default)
    return getattr(cfg, key, default)
