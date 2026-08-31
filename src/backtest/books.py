"""Python source-of-truth backtest for the three research books."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from ..data.store import DEFAULT_DB_PATH
from ..exchange.market_data import Candle
from ..policy.btc_regime import BtcRegime, btc_regime_from_cross_asset
from ..research.books.alt_short import check_alt_short
from ..research.books.btc_long import check_btc_long
from ..research.books.hype_long import check_hype_long
from ..signals.filters import SignalDecision
from .baselines import baseline_report, research_metrics
from .costs import CostsConfig
from .engine import BacktestTrade
from .simulate import simulate_decisions
from .vbt_signals import build_features, signal_snapshot
from .walk_forward import DAY_MS

MACRO_LOOKBACK_MS = 14 * 24 * 60 * 60 * 1000
MIN_CANDLES = 60
RESEARCH_BOOKS: tuple[str, ...] = ("BTC_LONG", "HYPE_LONG", "ALT_SHORT")
DEFAULT_QUALITY = {
    "spread_bps": Decimal("2"),
    "slippage_est_bps": Decimal("5"),
    "funding": Decimal("0.0001"),
}


@dataclass
class BookReport:
    """One book backtest, including baselines, OOS split, and missing-data log."""

    book: str
    asset: str
    trades: list[BacktestTrade]
    metrics: dict[str, Any]
    baselines: dict[str, Any]
    is_metrics: dict[str, Any]
    oos_metrics: dict[str, Any]
    regime_splits: dict[str, dict[str, Any]]
    candidate_count: int
    quality_blocked: int
    missing_data: list[str]
    enabled_by_default: bool
    paper_only: bool
    message: str
    walk_forward: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class BookBacktest:
    """Run one research book. Books are OFF unless this runner enables them."""

    def __init__(self, cfg_path: Path | str | None = None) -> None:
        self.cfg_path = Path("config/strategy.yaml") if cfg_path is None else Path(cfg_path)
        self.cfg = _load_yaml(self.cfg_path)
        research_path = Path("config/research_books.yaml")
        self.research_cfg = _load_yaml(research_path) if research_path.exists() else {}

    def run(
        self,
        book: str,
        *,
        db_path: Path | str = DEFAULT_DB_PATH,
        start_ms: int = 0,
        end_ms: int = 2**63 - 1,
        costs: CostsConfig | None = None,
        inject_quality: bool = False,
        walk_forward: bool = False,
    ) -> BookReport:
        """Load SQLite history and evaluate one book. Never places orders."""

        costs = costs or CostsConfig()
        book_id = str(book).upper()
        if book_id not in RESEARCH_BOOKS:
            raise ValueError(f"unknown research book {book}; expected {RESEARCH_BOOKS}")
        asset = "BTC" if book_id == "BTC_LONG" else "HYPE" if book_id == "HYPE_LONG" else None
        path = Path(db_path)
        if book_id == "ALT_SHORT":
            return self._run_alt_short(path, start_ms, end_ms, costs, inject_quality, walk_forward)

        assert asset is not None
        interval = str(self.cfg.get("entry_tf", "5m"))
        candles = _load_candles(path, asset, interval, start_ms, end_ms)
        if len(candles) < MIN_CANDLES and interval == "5m" and asset == "BTC":
            candles = _load_candles(path, asset, "1h", start_ms, end_ms)
            interval = "1h"
        if len(candles) < MIN_CANDLES:
            return _empty_report(
                book_id,
                asset,
                missing_data=[f"{asset}_{interval}_candles"],
                message=f"insufficient {asset} {interval} candles: {len(candles)}",
            )

        btc_candles = _load_candles_multi(path, "BTC", ("1h", "4h"), start_ms - MACRO_LOOKBACK_MS, end_ms)
        eth_candles = _load_candles_multi(path, "ETH", ("1h", "4h"), start_ms - MACRO_LOOKBACK_MS, end_ms)
        if not btc_candles:
            return _empty_report(
                book_id,
                asset,
                missing_data=["btc_1h_4h_candles"],
                message="real BTC 1h/4h candles missing; refusing synthetic HYPE-as-BTC regime",
            )
        features = build_features(candles, self.cfg, btc_candles=btc_candles, eth_candles=eth_candles)
        quality = DEFAULT_QUALITY if inject_quality else None
        return self.run_features(
            book_id,
            features,
            costs=costs,
            quality=quality,
            walk_forward=walk_forward,
            extra_missing=[],
        )

    def run_features(
        self,
        book: str,
        features: dict[str, Any],
        *,
        costs: CostsConfig,
        quality: dict[str, Any] | None = None,
        walk_forward: bool = False,
        extra_missing: list[str] | None = None,
        alt_extras: list[dict[str, Any]] | None = None,
    ) -> BookReport:
        """Evaluate a book on pre-built features (used by tests and SQLite path)."""

        book_id = str(book).upper()
        n = len(features.get("close", []))
        btc_regimes = [
            btc_regime_from_cross_asset(features.get("cross_asset", {}), index) for index in range(n)
        ]
        decisions: list[SignalDecision | None] = []
        candidates = 0
        quality_blocked = 0
        missing: list[str] = list(extra_missing or [])
        for index in range(n):
            snap = _book_snapshot(features, index, book_id, quality, alt_extras)
            decision = _check_book(book_id, snap, self.cfg)
            if decision.fire:
                candidates += 1
                decisions.append(decision)
            else:
                decisions.append(None)
                if decision.invalidation_reason in {"MARKET_QUALITY_MISSING", "MARKET_QUALITY_UNSAFE"}:
                    quality_blocked += 1
                extra = decision.extra or {}
                for item in extra.get("missing_data", []) or []:
                    if item not in missing:
                        missing.append(str(item))

        flatten = book_id in {"BTC_LONG", "HYPE_LONG"}
        trades = simulate_decisions(
            features,
            decisions,
            cfg=self.cfg,
            costs=costs,
            btc_regimes=btc_regimes,
            flatten_when_btc_not_up=flatten,
        )
        is_trades, oos_trades = _time_split(trades)
        report = BookReport(
            book=book_id,
            asset=str(features.get("asset", "")),
            trades=trades,
            metrics=research_metrics(trades, features),
            baselines=baseline_report(
                features,
                book=book_id,  # type: ignore[arg-type]
                strategy_trades=trades,
                cfg=self.cfg,
                costs=costs,
                btc_regimes=btc_regimes,
            ),
            is_metrics=research_metrics(is_trades, features),
            oos_metrics=research_metrics(oos_trades, features),
            regime_splits=_regime_splits(trades, btc_regimes, features),
            candidate_count=candidates,
            quality_blocked=quality_blocked,
            missing_data=missing,
            enabled_by_default=False,
            paper_only=True,
            message="ok" if not missing else f"missing_data:{','.join(missing)}",
            extra={
                "btc_regime_counts": _count_regimes(btc_regimes),
                "inject_quality": quality is not None,
                "rejected_generic": False,
            },
        )
        if walk_forward:
            report.walk_forward = _walk_forward_metrics(
                features, book_id, self.cfg, costs, quality, alt_extras
            )
        return report

    def run_all(
        self,
        *,
        db_path: Path | str = DEFAULT_DB_PATH,
        start_ms: int = 0,
        end_ms: int = 2**63 - 1,
        costs: CostsConfig | None = None,
        inject_quality: bool = False,
    ) -> dict[str, BookReport]:
        """Run each book separately. Does not enable a combined live portfolio."""

        return {
            book: self.run(
                book,
                db_path=db_path,
                start_ms=start_ms,
                end_ms=end_ms,
                costs=costs,
                inject_quality=inject_quality,
            )
            for book in RESEARCH_BOOKS
        }

    def _run_alt_short(
        self,
        db_path: Path,
        start_ms: int,
        end_ms: int,
        costs: CostsConfig,
        inject_quality: bool,
        walk_forward: bool,
    ) -> BookReport:
        assets = _list_assets(db_path)
        alts = [asset for asset in assets if asset not in {"BTC", "HYPE", "ETH"}]
        missing = []
        if not alts:
            missing.append("alt_universe_candles")
        oi_assets = _assets_with_table(db_path, "open_interest", alts)
        funding_assets = _assets_with_table(db_path, "funding", alts)
        if alts and not oi_assets:
            missing.append("per_alt_open_interest")
        if alts and not funding_assets:
            missing.append("per_alt_funding")
        liq_markets = _liquidation_markets(db_path)
        if alts and not (liq_markets & set(alts)):
            missing.append("per_alt_liquidations")
        if (
            "per_alt_open_interest" in missing
            or "per_alt_funding" in missing
            or "per_alt_liquidations" in missing
            or not alts
        ):
            return _empty_report(
                "ALT_SHORT",
                "ALT",
                missing_data=missing or ["alt_oi_funding_depth_liq"],
                message="ALT_SHORT_XYZ stub: per-alt OI/funding/depth/liq missing; returning no trades",
            )

        usable = [asset for asset in alts if asset in oi_assets and asset in funding_assets]
        if not usable:
            return _empty_report(
                "ALT_SHORT",
                "ALT",
                missing_data=["per_alt_oi_and_funding_overlap"],
                message="X_SIGNAL stub: no alt has both OI and funding",
            )

        all_trades: list[BacktestTrade] = []
        missing_acc: list[str] = list(missing)
        combined_features: dict[str, Any] | None = None
        quality = DEFAULT_QUALITY if inject_quality else None
        for asset in usable:
            candles = _load_candles(db_path, asset, "5m", start_ms, end_ms)
            if len(candles) < MIN_CANDLES:
                missing_acc.append(f"{asset}_5m_candles")
                continue
            btc_candles = _load_candles_multi(
                db_path, "BTC", ("1h", "4h"), start_ms - MACRO_LOOKBACK_MS, end_ms
            )
            features = build_features(candles, self.cfg, btc_candles=btc_candles, eth_candles=None)
            extras = _alt_series(db_path, asset, features["ts_ms"], start_ms, end_ms)
            report = self.run_features(
                "ALT_SHORT",
                features,
                costs=costs,
                quality=quality,
                walk_forward=False,
                extra_missing=[],
                alt_extras=extras,
            )
            all_trades.extend(report.trades)
            for item in report.missing_data:
                if item not in missing_acc:
                    missing_acc.append(item)
            combined_features = features
        features = combined_features or {"close": [], "asset": "ALT"}
        is_trades, oos_trades = _time_split(all_trades)
        return BookReport(
            book="ALT_SHORT",
            asset="ALT",
            trades=all_trades,
            metrics=research_metrics(all_trades, features),
            baselines=baseline_report(
                features,
                book="ALT_SHORT",
                strategy_trades=all_trades,
                cfg=self.cfg,
                costs=costs,
            )
            if combined_features is not None
            else {"cash": research_metrics([], None), "notes": "no_alt_features"},
            is_metrics=research_metrics(is_trades, features),
            oos_metrics=research_metrics(oos_trades, features),
            regime_splits={},
            candidate_count=len(all_trades),
            quality_blocked=0,
            missing_data=missing_acc,
            enabled_by_default=False,
            paper_only=True,
            message="ok" if all_trades else f"no_trades missing={missing_acc}",
            extra={"alts_considered": usable, "inject_quality": inject_quality},
        )


def _check_book(book: str, snap: dict[str, Any], cfg: Any) -> SignalDecision:
    if book == "BTC_LONG":
        return check_btc_long(snap, cfg, enabled=True)
    if book == "HYPE_LONG":
        return check_hype_long(snap, cfg, enabled=True)
    return check_alt_short(snap, cfg, enabled=True)


def _book_snapshot(
    features: dict[str, Any],
    index: int,
    book: str,
    quality: dict[str, Any] | None,
    alt_extras: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    side = "short" if book == "ALT_SHORT" else "long"
    snap = signal_snapshot(features, index, side=side)
    cross = features.get("cross_asset", {})
    snap["btc_trend_4h_up"] = _at(cross.get("btc_4h_trend_up", []), index)
    snap["btc_trend_1h_up"] = _at(cross.get("btc_1h_trend_up", []), index)
    snap["btc_4h_up"] = snap["btc_trend_4h_up"]
    snap["btc_1h_up"] = snap["btc_trend_1h_up"]
    if quality:
        snap.update(quality)
    if alt_extras and index < len(alt_extras):
        snap.update(alt_extras[index])
    return snap


def _alt_series(
    db_path: Path,
    asset: str,
    ts_ms: list[int],
    start_ms: int,
    end_ms: int,
) -> list[dict[str, Any]]:
    oi_points = _load_oi(db_path, asset, start_ms, end_ms)
    funding_points = _load_funding_points(db_path, asset, start_ms, end_ms)
    rows: list[dict[str, Any]] = []
    for ts in ts_ms:
        oi_now, oi_prev = _asof_pair(oi_points, ts)
        fund_now, fund_hist = (
            _asof_value(funding_points, ts),
            [p[1] for p in funding_points if p[0] <= ts][-168:],
        )
        extra: dict[str, Any] = {}
        if oi_now is None:
            extra["oi_rising"] = None
            extra["oi_elevated"] = None
        else:
            extra["oi_rising"] = oi_prev is not None and oi_now > oi_prev
            extra["oi_elevated"] = oi_prev is not None and oi_now >= oi_prev
        if fund_now is None:
            extra["funding"] = None
            extra["funding_percentile"] = None
        else:
            extra["funding"] = fund_now
            extra["funding_percentile"] = _percentile(fund_now, fund_hist)
        rows.append(extra)
    return rows


def _walk_forward_metrics(
    features: dict[str, Any],
    book: str,
    cfg: Any,
    costs: CostsConfig,
    quality: dict[str, Any] | None,
    alt_extras: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    ts = features.get("ts_ms", [])
    if len(ts) < 80:
        return {"windows": 0, "message": "insufficient_bars_for_walk_forward"}
    start = int(ts[0])
    end = int(ts[-1])
    train_ms = 40 * DAY_MS
    test_ms = 10 * DAY_MS
    windows = []
    cursor = start
    runner = BookBacktest.__new__(BookBacktest)
    runner.cfg = cfg
    runner.research_cfg = {}
    while cursor + train_ms + test_ms <= end:
        test_start = cursor + train_ms
        test_end = test_start + test_ms
        mask = [test_start <= int(value) <= test_end for value in ts]
        subset = _mask_features(features, mask)
        extras = None
        if alt_extras is not None:
            extras = [row for row, keep in zip(alt_extras, mask, strict=False) if keep]
        if len(subset.get("close", [])) >= 30:
            report = runner.run_features(book, subset, costs=costs, quality=quality, alt_extras=extras)
            windows.append(
                {"n": report.metrics.get("n", 0), "profit_factor": report.metrics.get("profit_factor", 0.0)}
            )
        cursor += test_ms
    return {"windows": len(windows), "oos": windows}


def _mask_features(features: dict[str, Any], mask: list[bool]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in features.items():
        if isinstance(value, list) and len(value) == len(mask):
            out[key] = [item for item, keep in zip(value, mask, strict=True) if keep]
        elif isinstance(value, dict):
            nested = {}
            for nested_key, nested_value in value.items():
                if isinstance(nested_value, list) and len(nested_value) == len(mask):
                    nested[nested_key] = [item for item, keep in zip(nested_value, mask, strict=True) if keep]
                else:
                    nested[nested_key] = nested_value
            out[key] = nested
        else:
            out[key] = value
    return out


def _time_split(trades: list[BacktestTrade]) -> tuple[list[BacktestTrade], list[BacktestTrade]]:
    if len(trades) < 2:
        return trades, []
    times = sorted(trade.entry_ts_ms for trade in trades)
    cut = times[max(0, int(len(times) * 0.7) - 1)]
    is_trades = [trade for trade in trades if trade.entry_ts_ms <= cut]
    oos = [trade for trade in trades if trade.entry_ts_ms > cut]
    return is_trades, oos


def _regime_splits(
    trades: list[BacktestTrade],
    btc_regimes: list[BtcRegime],
    features: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    ts = features.get("ts_ms", [])
    grouped: dict[str, list[BacktestTrade]] = {}
    for trade in trades:
        regime = "UNKNOWN"
        for index, stamp in enumerate(ts):
            if int(stamp) == trade.entry_ts_ms and index < len(btc_regimes):
                regime = btc_regimes[index].value
                break
        grouped.setdefault(regime, []).append(trade)
    return {key: research_metrics(value, features) for key, value in grouped.items()}


def _count_regimes(regimes: list[BtcRegime]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for regime in regimes:
        counts[regime.value] = counts.get(regime.value, 0) + 1
    return counts


def _empty_report(book: str, asset: str, *, missing_data: list[str], message: str) -> BookReport:
    empty = research_metrics([])
    return BookReport(
        book=book,
        asset=asset,
        trades=[],
        metrics=empty,
        baselines={"cash": empty, "notes": message},
        is_metrics=empty,
        oos_metrics=empty,
        regime_splits={},
        candidate_count=0,
        quality_blocked=0,
        missing_data=missing_data,
        enabled_by_default=False,
        paper_only=True,
        message=message,
    )


def _load_candles(db_path: Path, asset: str, interval: str, start_ms: int, end_ms: int) -> list[Candle]:
    return _load_candles_multi(db_path, asset, (interval,), start_ms, end_ms)


def _load_candles_multi(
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


def _list_assets(db_path: Path) -> list[str]:
    if not db_path.exists():
        return []
    try:
        with sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) as conn:
            rows = conn.execute("SELECT DISTINCT asset FROM candles ORDER BY asset").fetchall()
    except sqlite3.Error:
        return []
    return [str(row[0]).upper() for row in rows]


def _liquidation_markets(db_path: Path) -> set[str]:
    if not db_path.exists():
        return set()
    try:
        with sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) as conn:
            rows = conn.execute("SELECT DISTINCT market FROM liquidation_events").fetchall()
    except sqlite3.Error:
        return set()
    return {str(row[0]).upper() for row in rows}


def _assets_with_table(db_path: Path, table: str, assets: list[str]) -> set[str]:
    if not db_path.exists() or not assets:
        return set()
    try:
        with sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) as conn:
            rows = conn.execute(f"SELECT DISTINCT asset FROM {table}").fetchall()
    except sqlite3.Error:
        return set()
    present = {str(row[0]).upper() for row in rows}
    return {asset for asset in assets if asset in present}


def _load_oi(db_path: Path, asset: str, start_ms: int, end_ms: int) -> list[tuple[int, Decimal]]:
    try:
        with sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) as conn:
            rows = conn.execute(
                "SELECT ts_ms, oi FROM open_interest WHERE asset = ? AND ts_ms BETWEEN ? AND ? ORDER BY ts_ms ASC",
                (asset, start_ms, end_ms),
            ).fetchall()
    except sqlite3.Error:
        return []
    return [(int(row[0]), Decimal(str(row[1]))) for row in rows]


def _load_funding_points(db_path: Path, asset: str, start_ms: int, end_ms: int) -> list[tuple[int, Decimal]]:
    try:
        with sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) as conn:
            rows = conn.execute(
                "SELECT ts_ms, rate FROM funding WHERE asset = ? AND ts_ms BETWEEN ? AND ? ORDER BY ts_ms ASC",
                (asset, start_ms, end_ms),
            ).fetchall()
    except sqlite3.Error:
        return []
    return [(int(row[0]), Decimal(str(row[1]))) for row in rows]


def _asof_pair(points: list[tuple[int, Decimal]], ts_ms: int) -> tuple[Decimal | None, Decimal | None]:
    current: Decimal | None = None
    previous: Decimal | None = None
    for stamp, value in points:
        if stamp > ts_ms:
            break
        previous = current
        current = value
    return current, previous


def _asof_value(points: list[tuple[int, Decimal]], ts_ms: int) -> Decimal | None:
    current, _ = _asof_pair(points, ts_ms)
    return current


def _percentile(value: Decimal, history: list[Decimal]) -> float | None:
    if not history:
        return None
    ordered = sorted(history)
    rank = sum(1 for item in ordered if item <= value)
    return 100.0 * rank / len(ordered)


def _at(values: list[Any], index: int) -> Any:
    if not values:
        return None
    return values[min(max(index, 0), len(values) - 1)]


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, dict) else {}
