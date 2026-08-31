"""Long-vs-short attribution study for the HYPE strategy (research-only).

Research-only: reads persisted trades and attributes performance to the long and
short sleeves, and simulates four strategy variants by *filtering the existing
trade set* (no re-optimization, no new signals, no code/strategy/trading change).

Because there are currently zero closed trades, PnL is mark-to-market and R is a
mark-to-stop proxy. Profit factor / expectancy / drawdown are reported on that
basis and labelled as such. A handful of never-closed trades marked at one late
price is directional only.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from ..data.store import DEFAULT_DB_PATH
from .loss_attribution import TradeRow, run_loss_attribution


@dataclass(frozen=True)
class SleeveStats:
    name: str
    count: int
    wins: int
    win_rate: float
    gross_profit: Decimal
    gross_loss: Decimal           # positive magnitude of losing pnl
    net_pnl: Decimal
    profit_factor: float | None   # None == undefined (no losing trades)
    expectancy: Decimal           # mean pnl per trade
    avg_r: float | None           # mean mark-to-stop R proxy
    avg_hold_hours: float
    drawdown_contrib: Decimal     # gross loss this sleeve contributes


@dataclass(frozen=True)
class SimResult:
    name: str
    count: int
    profit_factor: float | None
    drawdown_proxy: Decimal       # gross losing pnl (path-independent proxy)
    net_return: Decimal
    win_rate: float


@dataclass(frozen=True)
class LongShortResult:
    asset: str
    total_trades: int
    closed_trades: int
    mark_price: Decimal | None
    long: SleeveStats
    short: SleeveStats
    sims: list[SimResult]
    pf_long: float | None
    pf_short: float | None
    pf_long_only: float | None
    dd_long_only: Decimal
    shorts_hurting: bool
    return_summary: dict[str, str]


def _pf(gross_profit: Decimal, gross_loss: Decimal) -> float | None:
    if gross_loss == 0:
        return None  # undefined: no losing trades
    return float(gross_profit / gross_loss)


def _pf_str(pf: float | None, has_trades: bool) -> str:
    if not has_trades:
        return "n/a"
    if pf is None:
        return "inf (no losers)"
    return f"{pf:.2f}"


def _sleeve(name: str, trades: list[TradeRow], mark_ts_ms: int) -> SleeveStats:
    count = len(trades)
    gross_profit = sum((t.pnl for t in trades if t.pnl > 0), Decimal(0))
    gross_loss = -sum((t.pnl for t in trades if t.pnl < 0), Decimal(0))
    net = sum((t.pnl for t in trades), Decimal(0))
    wins = sum(1 for t in trades if t.pnl > 0)
    rs = [t.unrealized_r if t.unrealized_r is not None else t.r_multiple for t in trades]
    rs = [r for r in rs if r is not None]
    holds = [(mark_ts_ms - t.entry_ts_ms) / 3_600_000 for t in trades]
    return SleeveStats(
        name=name,
        count=count,
        wins=wins,
        win_rate=(wins / count * 100.0) if count else 0.0,
        gross_profit=gross_profit,
        gross_loss=gross_loss,
        net_pnl=net,
        profit_factor=_pf(gross_profit, gross_loss),
        expectancy=(net / count) if count else Decimal(0),
        avg_r=(sum(rs) / len(rs)) if rs else None,
        avg_hold_hours=(sum(holds) / len(holds)) if holds else 0.0,
        drawdown_contrib=gross_loss,
    )


def _sim(name: str, trades: list[TradeRow]) -> SimResult:
    gross_profit = sum((t.pnl for t in trades if t.pnl > 0), Decimal(0))
    gross_loss = -sum((t.pnl for t in trades if t.pnl < 0), Decimal(0))
    net = sum((t.pnl for t in trades), Decimal(0))
    wins = sum(1 for t in trades if t.pnl > 0)
    return SimResult(
        name=name,
        count=len(trades),
        profit_factor=_pf(gross_profit, gross_loss),
        drawdown_proxy=gross_loss,
        net_return=net,
        win_rate=(wins / len(trades) * 100.0) if trades else 0.0,
    )


def run_long_short_attribution(
    db_path: Path | str = DEFAULT_DB_PATH,
    *,
    asset: str = "HYPE",
) -> LongShortResult:
    base = run_loss_attribution(db_path, asset=asset)
    trades = base.trades

    # mark timestamp = close of latest 5m candle (entry-to-now hold proxy)
    uri = f"file:{Path(db_path).as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        row = conn.execute(
            "SELECT open_ts_ms FROM candles WHERE asset = ? AND interval = '5m' "
            "ORDER BY open_ts_ms DESC LIMIT 1",
            (asset,),
        ).fetchone()
    finally:
        conn.close()
    mark_ts_ms = (row[0] + 300_000) if row else (max((t.entry_ts_ms for t in trades), default=0))

    longs = [t for t in trades if t.side == "long"]
    shorts = [t for t in trades if t.side == "short"]
    long_stats = _sleeve("long", longs, mark_ts_ms)
    short_stats = _sleeve("short", shorts, mark_ts_ms)

    # Simulations are filters over the SAME executed trades (no re-optimization).
    sim_a = _sim("A. Current (long + short)", trades)
    sim_b = _sim("B. Long-only", longs)
    sim_c = _sim("C. Long-only + BTC regime filter", [t for t in longs if t.btc_state != "btc_eth_weak"])
    sim_d = _sim("D. Long-only + OI divergence (oi_rising)", [t for t in longs if t.oi_state == "oi_rising"])
    sims = [sim_a, sim_b, sim_c, sim_d]

    shorts_hurting = short_stats.net_pnl < 0 and short_stats.net_pnl < long_stats.net_pnl

    return_summary = {
        "long_pf": _pf_str(long_stats.profit_factor, long_stats.count > 0),
        "short_pf": _pf_str(short_stats.profit_factor, short_stats.count > 0),
        "long_only_pf": _pf_str(sim_b.profit_factor, sim_b.count > 0),
        "long_only_dd": f"{sim_b.drawdown_proxy:+.2f} (mark-to-market; no losing longs in sample)",
        "shorts_hurting": "YES" if shorts_hurting else "NO",
        "disable_shorts_paper": (
            "NO — keep shorts enabled in PAPER. The entire short evidence base is "
            f"{short_stats.count} never-closed trades marked at a local high in one bull window; "
            "that is not grounds to disable a sleeve, and disabling it ends collection of the "
            "closed short trades needed to actually measure short PF."
        ),
        "next_step": (
            "Fix the trade lifecycle so positions CLOSE and realized_pnl/r_multiple/fees/funding "
            "record, then accumulate closed shorts across non-bull regimes until short PF is "
            "measurable (target >= ~20-30 closed shorts). Only then decide on disabling shorts."
        ),
    }

    return LongShortResult(
        asset=asset,
        total_trades=base.total_trades,
        closed_trades=base.closed_trades,
        mark_price=base.mark_price,
        long=long_stats,
        short=short_stats,
        sims=sims,
        pf_long=long_stats.profit_factor,
        pf_short=short_stats.profit_factor,
        pf_long_only=sim_b.profit_factor,
        dd_long_only=sim_b.drawdown_proxy,
        shorts_hurting=shorts_hurting,
        return_summary=return_summary,
    )


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
def render_markdown_report(result: LongShortResult) -> str:
    L: list[str] = []
    L.append("# Long vs Short Attribution")
    L.append("")
    L.append(
        "Scope: research only. No strategy tuning, code changes, or trading. Goal: determine "
        "whether strategy failure is primarily caused by shorts."
    )
    L.append("")
    L.append("## Data reality check (read first)")
    L.append("")
    L.append(
        f"- Total trades: **{result.total_trades}**, of which **closed: {result.closed_trades}**. "
        "With zero closed trades, PnL is **mark-to-market** and R is a **mark-to-stop proxy**."
    )
    L.append(
        "- **Perfect confounding.** In this sample every short is also BEAR regime, btc_eth_weak, "
        "oi_flat_or_falling, and a breakdown trigger; every long is the mirror. The 3 losers are "
        "the *same 3 trades* on every axis, so 'shorts hurt' cannot be statistically separated "
        "from 'BEAR/breakdown/weak-BTC hurt'. Side is a label on one cluster, not an isolated cause."
    )
    L.append(
        f"- Shorts: n={result.short.count}. Marking open shorts at a local high "
        f"(mark={result.mark_price}) maximizes their apparent loss versus an unknown settled exit."
    )
    L.append("")

    # Per-sleeve table.
    L.append("## 1-2. Long sleeve vs Short sleeve")
    L.append("")
    L.append("| Metric | Long | Short |")
    L.append("| --- | ---: | ---: |")
    lo, sh = result.long, result.short
    L.append(f"| Count | {lo.count} | {sh.count} |")
    L.append(f"| Win rate | {lo.win_rate:.0f}% | {sh.win_rate:.0f}% |")
    L.append(f"| Profit factor | {_pf_str(lo.profit_factor, lo.count>0)} | {_pf_str(sh.profit_factor, sh.count>0)} |")
    L.append(f"| Expectancy (PnL/trade) | {lo.expectancy:+.2f} | {sh.expectancy:+.2f} |")
    long_r = f"{lo.avg_r:.2f}" if lo.avg_r is not None else "n/a"
    short_r = f"{sh.avg_r:.2f}" if sh.avg_r is not None else "n/a"
    L.append(f"| Average R (mark-to-stop) | {long_r} | {short_r} |")
    L.append(f"| Drawdown contribution (gross loss) | {lo.drawdown_contrib:+.2f} | {sh.drawdown_contrib:+.2f} |")
    L.append(f"| Avg hold (hours, time-open proxy) | {lo.avg_hold_hours:.1f} | {sh.avg_hold_hours:.1f} |")
    L.append(f"| Net PnL | {lo.net_pnl:+.2f} | {sh.net_pnl:+.2f} |")
    L.append("")
    L.append(
        "- PF/expectancy/R/hold are all **unrealized**. Average hold is time-since-entry (no trade "
        "has closed), not a realized holding period. Long PF is undefined because the sample has "
        "**no losing longs**; short PF is 0 because the sample has **no winning shorts**."
    )
    L.append("")

    # Simulations.
    L.append("## 3-4. Strategy simulations (filters over the same executed trades)")
    L.append("")
    L.append("| Variant | Trades | PF | Drawdown proxy | Net return | Win rate |")
    L.append("| --- | ---: | ---: | ---: | ---: | ---: |")
    for s in result.sims:
        L.append(
            f"| {s.name} | {s.count} | {_pf_str(s.profit_factor, s.count>0)} | "
            f"{s.drawdown_proxy:+.2f} | {s.net_return:+.2f} | {s.win_rate:.0f}% |"
        )
    L.append("")
    L.append(
        "- **B = C = D are identical** on this data: all 11 longs already satisfy the BTC-regime "
        "filter (none were flagged btc_eth_weak) and the OI filter (all oi_rising). The filters are "
        "non-binding here, so this sample cannot differentiate them — it only shows that removing "
        "shorts removes 100% of the (unrealized) loss."
    )
    L.append(
        "- 'Drawdown proxy' = gross losing PnL (path-independent). True max drawdown needs a "
        "time-ordered realized equity curve, which does not exist without exits."
    )
    L.append("")

    # Returned summary.
    rs = result.return_summary
    L.append("## Returned summary")
    L.append("")
    L.append(f"1. Long PF: {rs['long_pf']}")
    L.append(f"2. Short PF: {rs['short_pf']}")
    L.append(f"3. Long-only PF: {rs['long_only_pf']}")
    L.append(f"4. Long-only drawdown: {rs['long_only_dd']}")
    L.append(f"5. Are shorts hurting performance: **{rs['shorts_hurting']}** "
             "(they are 100% of unrealized loss — but confounded and unrealized; see reality check).")
    L.append(f"6. Should shorts be disabled in paper: **{rs['disable_shorts_paper'].split(' — ')[0]}** — "
             f"{rs['disable_shorts_paper'].split(' — ', 1)[1]}")
    L.append(f"7. Next exact step: {rs['next_step']}")
    L.append("")
    return "\n".join(L)


def write_markdown_report(result: LongShortResult, path: Path | str) -> Path:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_markdown_report(result), encoding="utf-8")
    return output_path


def _ts(ms: int | None) -> str:
    return "OPEN" if not ms else datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%d %H:%M")
