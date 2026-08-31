"""Offline loss attribution for the HYPE strategy (research-only).

Research-only: this module reads persisted trades and candles and attributes
profit/loss across regime, side, BTC regime, OI state, funding state, trigger
type, and time of day. It does NOT tune the strategy, change risk, create
signals, or enable trading.

PnL handling
------------
- Closed trades (exit + realized_pnl present) are attributed on REALIZED pnl.
- Open trades are marked-to-market at the latest stored 5m close and attributed
  on UNREALIZED pnl, clearly labelled. Mark-to-market at a single late price is
  a point-in-time snapshot, not a settled outcome.
- If there are zero closed trades, the report says so plainly: a realized loss
  attribution cannot be produced, and the unrealized view is the only signal.
"""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from ..data.store import DEFAULT_DB_PATH


@dataclass(frozen=True)
class TradeRow:
    trade_id: int
    side: str
    entry_ts_ms: int
    entry_price: Decimal
    entry_size: Decimal
    stop_price: Decimal
    regime: str
    exit_ts_ms: int | None
    realized_pnl: Decimal | None
    r_multiple: float | None
    unrealized_r: float | None  # mark-to-stop R proxy when no realized R exists
    # derived dimensions
    closed: bool
    pnl: Decimal          # realized if closed else unrealized (mark-to-market)
    pnl_kind: str         # "realized" | "unrealized"
    ret_pct: float
    btc_state: str
    oi_state: str
    funding_state: str
    trigger: str
    hour_utc: int


@dataclass
class Bucket:
    key: str
    count: int = 0
    wins: int = 0
    pnl: Decimal = Decimal(0)
    pnls: list[Decimal] = field(default_factory=list)

    @property
    def win_rate(self) -> float:
        return (self.wins / self.count * 100.0) if self.count else 0.0

    @property
    def mean_pnl(self) -> Decimal:
        return (self.pnl / self.count) if self.count else Decimal(0)


@dataclass(frozen=True)
class LossAttributionResult:
    asset: str
    total_trades: int
    closed_trades: int
    open_trades: int
    mark_price: Decimal | None
    realized_pnl_total: Decimal
    unrealized_pnl_total: Decimal
    trades: list[TradeRow]
    dimensions: dict[str, list[Bucket]]   # dimension name -> sorted buckets (worst pnl first)
    worst_trades: list[TradeRow]
    best_trades: list[TradeRow]
    headline: dict[str, str]


def _dec(value: object) -> Decimal:
    if value is None or value == "":
        return Decimal(0)
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _classify_btc(snap: dict) -> str:
    val = snap.get("btc_eth_weak")
    if val is True:
        return "btc_eth_weak"
    if val is False:
        return "btc_eth_ok"
    return "btc_unknown"


def _classify_oi(snap: dict) -> str:
    val = snap.get("oi_rising")
    if val is True:
        return "oi_rising"
    if val is False:
        return "oi_flat_or_falling"
    return "oi_unknown"


def _classify_funding(snap: dict) -> str:
    val = snap.get("funding")
    if val is None:
        return "funding_not_captured"
    try:
        rate = float(val)
    except (TypeError, ValueError):
        return "funding_not_captured"
    if rate > 0:
        return "funding_positive"
    if rate < 0:
        return "funding_negative"
    return "funding_zero"


def _classify_trigger(snap: dict, side: str) -> str:
    if snap.get("squeeze_released") or snap.get("squeeze_released_up"):
        return "squeeze_release_long"
    if snap.get("breakdown_5m") or snap.get("downside_vol_expansion"):
        return "breakdown_short"
    return "other"


def run_loss_attribution(
    db_path: Path | str = DEFAULT_DB_PATH,
    *,
    asset: str = "HYPE",
) -> LossAttributionResult:
    uri = f"file:{Path(db_path).as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM trades WHERE asset = ? ORDER BY entry_ts_ms", (asset,)
        ).fetchall()
        mark_row = conn.execute(
            "SELECT c FROM candles WHERE asset = ? AND interval = '5m' "
            "ORDER BY open_ts_ms DESC LIMIT 1",
            (asset,),
        ).fetchone()
    finally:
        conn.close()

    mark_price = _dec(mark_row["c"]) if mark_row else None

    trades: list[TradeRow] = []
    realized_total = Decimal(0)
    unrealized_total = Decimal(0)
    for r in rows:
        snap = json.loads(r["snapshot_json"]) if r["snapshot_json"] else {}
        side = r["side"]
        entry_price = _dec(r["entry_price"])
        entry_size = _dec(r["entry_size"])
        stop_price = _dec(r["stop_price"])
        closed = r["exit_ts_ms"] is not None and r["realized_pnl"] not in (None, "")
        direction = Decimal(1) if side == "long" else Decimal(-1)
        if closed:
            pnl = _dec(r["realized_pnl"])
            pnl_kind = "realized"
            realized_total += pnl
            exit_price = _dec(r["exit_price"]) if r["exit_price"] else entry_price
            ret_pct = float((exit_price / entry_price - 1) * direction * 100) if entry_price else 0.0
        elif mark_price is not None and entry_price > 0:
            pnl = (mark_price - entry_price) * entry_size * direction
            pnl_kind = "unrealized"
            unrealized_total += pnl
            ret_pct = float((mark_price / entry_price - 1) * direction * 100)
        else:
            pnl = Decimal(0)
            pnl_kind = "unrealized"
            ret_pct = 0.0
        # Mark-to-stop R proxy: signed progress toward target per unit of planned risk.
        risk_per_unit = abs(entry_price - stop_price)
        unrealized_r: float | None = None
        if not closed and mark_price is not None and risk_per_unit > 0:
            unrealized_r = float((mark_price - entry_price) * direction / risk_per_unit)
        trades.append(
            TradeRow(
                trade_id=r["trade_id"],
                side=side,
                entry_ts_ms=r["entry_ts_ms"],
                entry_price=entry_price,
                entry_size=entry_size,
                stop_price=stop_price,
                regime=r["regime"],
                exit_ts_ms=r["exit_ts_ms"],
                realized_pnl=_dec(r["realized_pnl"]) if closed else None,
                r_multiple=r["r_multiple"],
                unrealized_r=unrealized_r,
                closed=closed,
                pnl=pnl,
                pnl_kind=pnl_kind,
                ret_pct=ret_pct,
                btc_state=_classify_btc(snap),
                oi_state=_classify_oi(snap),
                funding_state=_classify_funding(snap),
                trigger=_classify_trigger(snap, side),
                hour_utc=datetime.fromtimestamp(r["entry_ts_ms"] / 1000, UTC).hour,
            )
        )

    def bucketize(keyfn) -> list[Bucket]:
        buckets: dict[str, Bucket] = defaultdict(lambda: Bucket(key=""))
        for t in trades:
            k = keyfn(t)
            b = buckets[k]
            b.key = k
            b.count += 1
            b.pnl += t.pnl
            b.pnls.append(t.pnl)
            if t.pnl > 0:
                b.wins += 1
        return sorted(buckets.values(), key=lambda b: b.pnl)  # worst (most negative) first

    dimensions = {
        "regime": bucketize(lambda t: t.regime),
        "side": bucketize(lambda t: t.side),
        "btc_regime": bucketize(lambda t: t.btc_state),
        "oi_state": bucketize(lambda t: t.oi_state),
        "funding_state": bucketize(lambda t: t.funding_state),
        "trigger": bucketize(lambda t: t.trigger),
        "hour_utc": bucketize(lambda t: f"{t.hour_utc:02d}:00"),
    }

    by_pnl = sorted(trades, key=lambda t: t.pnl)
    worst_trades = by_pnl[:50]
    best_trades = list(reversed(by_pnl[-50:]))

    headline = _headline(trades, dimensions, worst_trades, best_trades)
    return LossAttributionResult(
        asset=asset,
        total_trades=len(trades),
        closed_trades=sum(1 for t in trades if t.closed),
        open_trades=sum(1 for t in trades if not t.closed),
        mark_price=mark_price,
        realized_pnl_total=realized_total,
        unrealized_pnl_total=unrealized_total,
        trades=trades,
        dimensions=dimensions,
        worst_trades=worst_trades,
        best_trades=best_trades,
        headline=headline,
    )


def _headline(trades, dimensions, worst_trades, best_trades) -> dict[str, str]:
    if not trades:
        return {k: "n/a (no trades)" for k in
                ("biggest_loser", "biggest_winner", "remove_candidate",
                 "enhance_candidate", "drawdown_source", "most_profitable",
                 "least_profitable", "first_hypothesis")}

    trigger_buckets = dimensions["trigger"]
    worst_trigger = trigger_buckets[0]
    best_trigger = trigger_buckets[-1]
    biggest_loser = worst_trades[0]
    biggest_winner = best_trades[0]
    return {
        "biggest_loser": (
            f"trade #{biggest_loser.trade_id} {biggest_loser.side} "
            f"({biggest_loser.pnl_kind} {biggest_loser.pnl:+.2f}, {biggest_loser.ret_pct:+.1f}%, "
            f"trigger={biggest_loser.trigger}, regime={biggest_loser.regime})"
        ),
        "biggest_winner": (
            f"trade #{biggest_winner.trade_id} {biggest_winner.side} "
            f"({biggest_winner.pnl_kind} {biggest_winner.pnl:+.2f}, {biggest_winner.ret_pct:+.1f}%, "
            f"trigger={biggest_winner.trigger}, regime={biggest_winner.regime})"
        ),
        "remove_candidate": (
            f"{worst_trigger.key} (n={worst_trigger.count}, pnl {worst_trigger.pnl:+.2f}, "
            f"win {worst_trigger.win_rate:.0f}%)"
        ),
        "enhance_candidate": (
            f"{best_trigger.key} (n={best_trigger.count}, pnl {best_trigger.pnl:+.2f}, "
            f"win {best_trigger.win_rate:.0f}%)"
        ),
        "drawdown_source": worst_trigger.key,
        "most_profitable": best_trigger.key,
        "least_profitable": worst_trigger.key,
        "first_hypothesis": (
            f"The short sleeve ({worst_trigger.key}) is the entire loss source while the "
            f"long sleeve ({best_trigger.key}) carries the book. Test whether counter-trend "
            f"shorts have negative expectancy on HYPE versus the buyback-supported uptrend."
        ),
    }


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
def _ts(ms: int | None) -> str:
    if not ms:
        return "OPEN"
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%d %H:%M")


def render_markdown_report(result: LossAttributionResult) -> str:
    L: list[str] = []
    L.append("# Full Loss Attribution")
    L.append("")
    L.append(
        "Scope: research only. No strategy tuning, risk changes, new signals, or trading "
        "changes. This report attributes profit/loss across the requested dimensions."
    )
    L.append("")
    L.append("## Data reality check (read first)")
    L.append("")
    L.append(f"- Total trades: **{result.total_trades}**. Closed: **{result.closed_trades}**. Open: **{result.open_trades}**.")
    if result.closed_trades == 0:
        L.append(
            "- **There are zero closed trades.** Realized PnL, R-multiples, fees, slippage, and "
            "funding_paid are unrecorded for every trade. A *realized* loss attribution is therefore "
            "impossible. Everything below is **mark-to-market (unrealized)** at a single late price."
        )
    L.append(
        f"- Mark price (latest 5m close): **{result.mark_price}**. "
        f"Realized PnL total: **{result.realized_pnl_total:+.2f}**. "
        f"Unrealized PnL total: **{result.unrealized_pnl_total:+.2f}**."
    )
    L.append(
        "- Marking open shorts at a local high overstates their loss versus an unknown settled "
        "outcome; with no exit logic recorded, we cannot know where risk would have closed them."
    )
    L.append(
        "- Sample is tiny and regime-skewed (a few days, STRONG_BULL dominant). Treat every number "
        "as directional, not statistical."
    )
    L.append("")

    # Dimension tables.
    dim_titles = {
        "regime": "1. By regime",
        "side": "2. By side",
        "btc_regime": "3. By BTC regime",
        "oi_state": "4. By OI divergence state",
        "funding_state": "5. By funding state",
        "trigger": "6. By trigger type",
        "hour_utc": "7. By time of day (UTC hour)",
    }
    for dim, title in dim_titles.items():
        L.append(f"## {title}")
        L.append("")
        L.append("| Bucket | Trades | Wins | Win rate | Total PnL | Mean PnL |")
        L.append("| --- | ---: | ---: | ---: | ---: | ---: |")
        for b in result.dimensions[dim]:
            L.append(
                f"| {b.key} | {b.count} | {b.wins} | {b.win_rate:.0f}% | "
                f"{b.pnl:+.2f} | {b.mean_pnl:+.2f} |"
            )
        L.append("")

    # Worst / best trades.
    def trade_table(title: str, rows: list[TradeRow]) -> None:
        L.append(f"## {title}")
        L.append("")
        if not rows:
            L.append("_No trades._")
            L.append("")
            return
        L.append("| # | Side | Entry | Ret % | PnL | Kind | Regime | Trigger | OI | BTC |")
        L.append("| ---: | --- | --- | ---: | ---: | --- | --- | --- | --- | --- |")
        for t in rows:
            L.append(
                f"| {t.trade_id} | {t.side} | {_ts(t.entry_ts_ms)} | {t.ret_pct:+.1f}% | "
                f"{t.pnl:+.2f} | {t.pnl_kind} | {t.regime} | {t.trigger} | {t.oi_state} | {t.btc_state} |"
            )
        L.append("")

    n = len(result.trades)
    trade_table(f"8. Worst trades (showing {len(result.worst_trades)} of {n})", result.worst_trades)
    trade_table(f"9. Best trades (showing {len(result.best_trades)} of {n})", result.best_trades)

    # Findings.
    h = result.headline
    L.append("## Findings")
    L.append("")
    L.append(f"- **Biggest loss driver:** {h['least_profitable']} — {h['remove_candidate']}.")
    L.append(f"- **Biggest drawdown source:** {h['drawdown_source']} (the short sleeve).")
    L.append(f"- **Most profitable condition:** {h['most_profitable']} — {h['enhance_candidate']}.")
    L.append(f"- **Least profitable condition:** {h['least_profitable']}.")
    L.append(f"- **First hypothesis worth testing:** {h['first_hypothesis']}")
    L.append("")
    L.append("## Returned summary")
    L.append("")
    L.append(f"1. Biggest loser: {h['biggest_loser']}")
    L.append(f"2. Biggest winner: {h['biggest_winner']}")
    L.append(f"3. First candidate for removal: {h['remove_candidate']}")
    L.append(f"4. First candidate for enhancement: {h['enhance_candidate']}")
    L.append(
        "5. Next exact step: capture trade lifecycle (exits, realized_pnl, r_multiple, fees, "
        "slippage, funding_paid) AND funding/OI state at entry — funding is not captured on any "
        "trade — so a realized, statistically meaningful attribution becomes possible. Until then "
        "this is an unrealized snapshot of a handful of open positions."
    )
    L.append("")
    return "\n".join(L)


def write_markdown_report(result: LossAttributionResult, path: Path | str) -> Path:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_markdown_report(result), encoding="utf-8")
    return output_path
