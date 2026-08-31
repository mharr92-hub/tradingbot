# ARCHITECTURE.md

Phase 0 blueprint for `hype-vol-bot`. Defines components, state machine, module signatures, persistence schema, logging, and test strategy. Implementation lives in Phase 1.

---

## 1. System overview

Two long-running containers share one SQLite database file.

```
                  ┌────────────────────────────────────────────┐
                  │              Hyperliquid Mainnet            │
                  └──────────┬──────────────────┬───────────────┘
                             │ REST              │ WebSocket
                             ▼                   ▼
   ┌─────────────────────────────────────────────────────────────┐
   │                    engine container                          │
   │                                                              │
   │   bot.startup ──► circuit (state) ──► execution.engine       │
   │      │                                       │               │
   │      │           ┌──────────────┐            ▼               │
   │      │           │  indicators  │     execution.reconcile    │
   │      │           │   signals    │     execution.stops/tp     │
   │      │           │   risk       │     exchange.orders        │
   │      │           └──────┬───────┘            │               │
   │      ▼                  ▼                    ▼               │
   │   data.feed (WS) ──► data.store (SQLite) ◄── journal         │
   │                              │                               │
   │   telemetry.alerts (Telegram) ◄── circuit / journal          │
   │   telemetry.heartbeat ──► healthcheck                        │
   └───────────────────────────────┬─────────────────────────────┘
                                   │ read-only
                                   ▼
                  ┌────────────────────────────────────────────┐
                  │           dashboard container               │
                  │   Streamlit (localhost:8501, SSH tunnel)    │
                  └────────────────────────────────────────────┘
```

**Invariants:**
- Exchange is the source of truth. Local state is a cache; reconciliation runs every loop tick.
- Single asset (HYPE), single open position max.
- Every order carries a `cloid` (client order ID) — placement is idempotent under retry.
- Hard stop-loss is placed as an **exchange-side reduce-only trigger** in the same tick as entry.
- Every trade is reproducible from the journal (full input snapshot stored at decision time).

---

## 2. Startup flow

```
        ┌──────────────────────────────────────────────────┐
        │                                                  │
        ▼                                                  │
   ┌─────────────┐  fail   ┌──────────────────────────┐    │
   │ validate_env│────────►│ exit non-zero, alert     │    │
   └─────┬───────┘         └──────────────────────────┘    │
         │ ok                                              │
         ▼                                                 │
   ┌─────────────┐  fail   ┌──────────────────────────┐    │
   │ connect_hl  │────────►│ retry 3x, then PANIC     │    │
   └─────┬───────┘         └──────────────────────────┘    │
         │ ok                                              │
         ▼                                                 │
   ┌─────────────┐  divergence  ┌─────────────────────┐    │
   │ sync_state  │─────────────►│ reconcile to truth  │    │
   └─────┬───────┘              └─────────────────────┘    │
         │ ok                                              │
         ▼                                                 │
   ┌─────────────┐  drop    ┌──────────────────────────┐   │
   │ start_ws    │─────────►│ reconnect with backoff   │───┘
   └─────┬───────┘          └──────────────────────────┘
         │ ok
         ▼
   ┌──────────────────┐
   │ warm_indicators  │   load last N candles into memory, prime EMAs/ATR
   └─────┬────────────┘
         │ ok
         ▼
   ┌──────────────────┐
   │ engine_active    │   transition BOOT → SYNC → READY
   └──────────────────┘
```

`validate_env` checks: required env vars present, wallet address ↔ API key signature roundtrip, clock drift vs NTP < 1s, SQLite file writable, log dir writable, Telegram bot token resolves.

---

## 3. Runtime state machine

States live in `src/bot/state.py`. Transitions enforced by `src/risk/circuit.py`. State is persisted to `bot_state` table on every transition (crash-safe).

```
                    ┌──────┐
                    │ BOOT │
                    └───┬──┘
                        │ env+hl+db ok
                        ▼
                    ┌──────┐
              ┌────►│ SYNC │◄──────── (re-reconcile on demand)
              │     └───┬──┘
              │         │ reconcile clean
              │         ▼
              │     ┌───────┐
              │     │ READY │◄────────────┐
              │     └───┬───┘             │
              │         │ signal fires    │ position closed
              │         ▼                 │
              │     ┌───────┐             │
              │     │ TRADE │─────────────┘
              │     └───┬───┘
              │         │ loss / drawdown / kill switch
              │         ▼
              │     ┌──────────┐  time/condition met
              ├─────│ COOLDOWN │──────────► READY
              │     └─────┬────┘
              │           │ further breach
              │           ▼
              │     ┌──────┐  /resume + clean reconcile
              ├─────│ HALT │────────────────────────────► SYNC
              │     └───┬──┘
              │         │ unrecoverable: API down, clock drift,
              │         │ price gap, signing failure, db corrupt
              │         ▼
              │     ┌───────┐
              │     │ PANIC │ → flatten if possible, alert, exit non-zero
              │     └───────┘
              │              (Docker restart policy: no auto-restart from PANIC;
              │               requires human to inspect, re-arm, redeploy)
              │
              └─────── any state can transition to PANIC
```

### Transition table

| From | To | Trigger | Side effects |
|---|---|---|---|
| BOOT | SYNC | env + hl + db validated | log boot_id |
| BOOT | PANIC | env invalid / hl unreachable after retries | alert, exit |
| SYNC | READY | reconcile shows no divergence | resume signal loop |
| SYNC | HALT | reconcile shows divergence we can't auto-fix | alert, await human |
| READY | TRADE | signal fires + all risk checks pass | enter position |
| TRADE | READY | position closed (TP/SL/time/manual) | record journal, update metrics |
| READY/TRADE | COOLDOWN | loss recorded, consec loss counter ↑ | block new entries, hold open |
| COOLDOWN | READY | cooldown timer expired AND consec losses < cap | resume |
| COOLDOWN | HALT | additional cap breach during cooldown | alert |
| READY/TRADE/COOLDOWN | HALT | daily/weekly loss cap, vol budget exhausted, kill switch | cancel pending, hold open if safe |
| HALT | SYNC | `/resume` issued AND full reconcile clean | re-arm |
| any | PANIC | API dead > 60s, clock drift, db corrupt, signing failure, unhandled exception | flatten if API alive, alert, exit |

**Allowed actions per state:**

| State | Read market | Place entry | Manage open pos | Cancel orders |
|---|---|---|---|---|
| BOOT | no | no | no | no |
| SYNC | yes | no | no | yes (reconcile) |
| READY | yes | yes | yes | yes |
| TRADE | yes | no (1 pos max) | yes | yes |
| COOLDOWN | yes | no | yes | yes |
| HALT | yes | no | hold only (SL stays) | yes (pending only) |
| PANIC | best-effort flatten | no | flatten attempt | yes |

---

## 4. Module signatures

All modules below are skeletons: imports, types, class/function signatures, one-line docstrings, and `TODO` markers. No business logic. Phase 1 fills the bodies.

### 4.1 `src/exchange/`

```python
# === src/exchange/__init__.py ===
from .hl_client import HyperliquidClient
from .orders import OrderManager, make_cloid
from .account import Account
from .market_data import MarketData

__all__ = ["HyperliquidClient", "OrderManager", "make_cloid", "Account", "MarketData"]


# === src/exchange/hl_client.py ===
from __future__ import annotations
from typing import Literal
from hyperliquid.info import Info
from hyperliquid.exchange import Exchange


class HyperliquidClient:
    """Thin wrapper over hyperliquid-python-sdk Info + Exchange clients with retry + health."""

    def __init__(self, wallet_address: str, api_secret: str, mode: Literal["mainnet", "testnet"]) -> None:
        # TODO: instantiate Info + Exchange against correct base URL; verify signature roundtrip
        ...

    @property
    def info(self) -> Info:
        """Read-only market + account info client."""
        # TODO
        ...

    @property
    def exchange(self) -> Exchange:
        """Authenticated order placement client."""
        # TODO
        ...

    def reconnect(self) -> None:
        """Force-reconnect underlying HTTP session after API outage."""
        # TODO
        ...

    def is_healthy(self) -> bool:
        """Round-trip a cheap call (clearinghouseState) to verify liveness."""
        # TODO
        ...


# === src/exchange/orders.py ===
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from .hl_client import HyperliquidClient

Side = Literal["buy", "sell"]


@dataclass(frozen=True)
class Fill:
    oid: int
    cloid: str
    price: Decimal
    size: Decimal
    side: Side
    ts_ms: int


@dataclass(frozen=True)
class OrderRef:
    oid: int
    cloid: str


@dataclass(frozen=True)
class TPLevel:
    r_multiple: float
    fraction: float
    trigger_price: Decimal


def make_cloid() -> str:
    """Generate a 128-bit hex client order id (idempotency key for retries)."""
    # TODO
    ...


class OrderManager:
    """All order placement goes through here. Every call is idempotent under retry via cloid."""

    def __init__(self, client: HyperliquidClient, asset: str) -> None:
        # TODO
        ...

    def place_market(self, side: Side, size: Decimal, cloid: str, max_slippage_bps: int) -> Fill:
        """IOC market order, slippage-capped. Returns filled price+size or raises SlippageExceeded."""
        # TODO
        ...

    def place_reduce_only_stop(self, side: Side, size: Decimal, trigger_price: Decimal, cloid: str) -> OrderRef:
        """Place exchange-side reduce-only trigger as hard SL. MUST succeed before engine considers entry complete."""
        # TODO
        ...

    def place_tp_ladder(self, levels: list[TPLevel], opposite_side: Side, total_size: Decimal) -> list[OrderRef]:
        """Place each TP as reduce-only limit at trigger_price with size = level.fraction * total_size."""
        # TODO
        ...

    def cancel(self, oid: int) -> bool:
        """Cancel by exchange order id. Returns True if cancelled or already gone."""
        # TODO
        ...

    def cancel_all_for_asset(self) -> int:
        """Cancel every open order on the configured asset. Returns count cancelled."""
        # TODO
        ...

    def get_open_orders(self) -> list[OrderRef]:
        """Live list from exchange (not local cache)."""
        # TODO
        ...


# === src/exchange/account.py ===
from __future__ import annotations
from decimal import Decimal
from typing import Optional
from .hl_client import HyperliquidClient


class Account:
    """All account-level reads. Always queries exchange — never trusts local cache for equity decisions."""

    def __init__(self, client: HyperliquidClient) -> None:
        # TODO
        ...

    def equity(self) -> Decimal:
        """Total account value in USDC (margin + unrealized PnL)."""
        # TODO
        ...

    def margin_used(self) -> Decimal:
        """USDC currently posted as margin against open positions."""
        # TODO
        ...

    def free_margin(self) -> Decimal:
        """Equity minus margin_used."""
        # TODO
        ...

    def leverage_used(self, asset: str) -> float:
        """notional / equity for the given asset's position. 0 if flat."""
        # TODO
        ...

    def liquidation_price(self, asset: str) -> Optional[Decimal]:
        """Exchange-reported liquidation price for the open position; None if flat."""
        # TODO
        ...


# === src/exchange/market_data.py ===
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from .hl_client import HyperliquidClient

Interval = Literal["1m", "5m", "15m", "1h", "4h", "1d"]


@dataclass(frozen=True)
class Candle:
    asset: str
    interval: Interval
    open_ts_ms: int
    o: Decimal
    h: Decimal
    l: Decimal
    c: Decimal
    v: Decimal


@dataclass(frozen=True)
class FundingPoint:
    asset: str
    ts_ms: int
    rate: Decimal  # per 8h


@dataclass(frozen=True)
class BookLevel:
    price: Decimal
    size: Decimal


@dataclass(frozen=True)
class BookSnapshot:
    asset: str
    ts_ms: int
    bids: list[BookLevel]
    asks: list[BookLevel]

    @property
    def mid(self) -> Decimal:
        # TODO
        ...

    @property
    def spread_bps(self) -> Decimal:
        # TODO
        ...


class MarketData:
    """REST-based historical + snapshot reads. Streaming lives in src/data/feed.py."""

    def __init__(self, client: HyperliquidClient) -> None:
        # TODO
        ...

    def candles(self, asset: str, interval: Interval, start_ms: int, end_ms: int) -> list[Candle]:
        """Pull historical OHLCV between [start_ms, end_ms]."""
        # TODO
        ...

    def funding_history(self, asset: str, start_ms: int, end_ms: int) -> list[FundingPoint]:
        """Pull historical funding rates."""
        # TODO
        ...

    def open_interest(self, asset: str) -> Decimal:
        """Current OI from meta endpoint."""
        # TODO
        ...

    def book(self, asset: str, depth: int = 10) -> BookSnapshot:
        """Top-N L2 snapshot."""
        # TODO
        ...
```

### 4.2 `src/data/`

```python
# === src/data/__init__.py ===
from .store import Store
from .feed import WSFeed
from .backfill import Backfiller


# === src/data/schema.py ===
"""SQLite DDL constants. Single source of truth for table definitions.

Migrations are applied by `scripts/init_db.py` via `apply_migrations(conn)`.
Schema version is tracked in the `schema_migrations` table.
"""
from __future__ import annotations
import sqlite3
from pathlib import Path

SCHEMA_VERSION: int = 1

MIGRATIONS_DIR: Path = Path(__file__).parent.parent.parent / "migrations"


def apply_migrations(conn: sqlite3.Connection) -> int:
    """Apply any migrations not yet recorded in schema_migrations. Returns count applied."""
    # TODO
    ...


def current_version(conn: sqlite3.Connection) -> int:
    """Highest applied migration version, or 0 if uninitialized."""
    # TODO
    ...


# === src/data/store.py ===
from __future__ import annotations
import sqlite3
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Iterator, Optional

from ..exchange.market_data import Candle, FundingPoint, BookSnapshot


@dataclass(frozen=True)
class OIPoint:
    asset: str
    ts_ms: int
    oi: Decimal


@dataclass(frozen=True)
class JournalEntry:
    ts_ms: int
    event: str          # "entry" | "exit" | "skip" | "partial" | "stop_moved" | ...
    side: Optional[str]
    reason: str
    snapshot_json: str  # full input snapshot at decision time
    risk_pct: Optional[float]
    r_multiple: Optional[float]
    slippage_bps: Optional[float]
    error_id: Optional[str]


@dataclass(frozen=True)
class MetricsSnapshot:
    ts_ms: int
    window: str         # "7d" | "30d" | "all"
    pf: float
    win_rate: float
    avg_win_r: float
    avg_loss_r: float
    max_dd: float
    sharpe: float
    sortino: float
    trades: int


@dataclass(frozen=True)
class RegimePoint:
    ts_ms: int
    regime: str
    composite: float
    structure: float
    btc_alignment: float
    vol_expansion: float
    buyback: float


@dataclass(frozen=True)
class RiskEvent:
    ts_ms: int
    kind: str           # "vol_budget_exhausted" | "daily_loss" | "kill_switch:spread" | ...
    detail_json: str


@dataclass(frozen=True)
class BotStateRow:
    ts_ms: int
    state: str
    reason: str
    boot_id: str


class Store:
    """Single SQLite gateway. WAL mode, busy_timeout=5000. All inserts are explicit-tx."""

    def __init__(self, db_path: Path) -> None:
        # TODO: open conn, set PRAGMA journal_mode=WAL, foreign_keys=ON, busy_timeout
        ...

    # --- ingest ---
    def insert_candle(self, c: Candle) -> None: ...                        # TODO
    def insert_candles(self, cs: list[Candle]) -> int: ...                 # TODO bulk
    def insert_funding(self, p: FundingPoint) -> None: ...                 # TODO
    def insert_open_interest(self, p: OIPoint) -> None: ...                # TODO
    def insert_book_snapshot(self, b: BookSnapshot) -> None: ...           # TODO (optional, debug only)

    # --- trade lifecycle ---
    def insert_trade(self, trade_row: dict) -> int: ...                    # TODO returns trade_id
    def upsert_position(self, pos_row: dict) -> None: ...                  # TODO
    def insert_order(self, order_row: dict) -> None: ...                   # TODO

    # --- ops / observability ---
    def append_journal(self, e: JournalEntry) -> None: ...                 # TODO
    def record_metric(self, m: MetricsSnapshot) -> None: ...               # TODO
    def record_regime(self, p: RegimePoint) -> None: ...                   # TODO
    def record_risk_event(self, e: RiskEvent) -> None: ...                 # TODO

    # --- bot state (crash-safe) ---
    def get_bot_state(self) -> Optional[BotStateRow]: ...                  # TODO latest row
    def set_bot_state(self, row: BotStateRow) -> None: ...                 # TODO append-only

    # --- reads for indicators / backtest / dashboard ---
    def read_candles(self, asset: str, interval: str, start_ms: int, end_ms: int) -> list[Candle]: ...  # TODO
    def read_journal(self, start_ms: int, end_ms: int) -> Iterator[JournalEntry]: ...                  # TODO
    def read_trades(self, start_ms: int, end_ms: int) -> list[dict]: ...                                # TODO
    def read_regime_history(self, start_ms: int, end_ms: int) -> list[RegimePoint]: ...                # TODO

    def close(self) -> None: ...                                            # TODO


# === src/data/feed.py ===
from __future__ import annotations
import asyncio
from typing import Awaitable, Callable
from .store import Store
from ..exchange.hl_client import HyperliquidClient

Handler = Callable[[dict], Awaitable[None]]


class WSFeed:
    """Hyperliquid WebSocket subscriber. Persists L2 + trades + candle closes to Store.

    Reconnect: exponential backoff, max 30s. If no message for >60s → mark unhealthy.
    """

    def __init__(self, client: HyperliquidClient, store: Store, asset: str) -> None:
        # TODO
        ...

    async def subscribe(self, channels: list[str]) -> None:
        """Subscribe to l2Book, trades, candle (5m, 1h, 4h) for asset."""
        # TODO
        ...

    def register_handler(self, channel: str, handler: Handler) -> None:
        """Allow engine to react to candle_close events synchronously with persistence."""
        # TODO
        ...

    async def run_forever(self) -> None:
        """Main loop. Reconnects with backoff. Calls handlers per message."""
        # TODO
        ...

    def last_message_age_s(self) -> float:
        """Seconds since last received message (any channel). Used by kill switch."""
        # TODO
        ...

    def is_healthy(self) -> bool:
        """last_message_age_s() < 60 AND socket open."""
        # TODO
        ...


# === src/data/backfill.py ===
from __future__ import annotations
from .store import Store
from ..exchange.market_data import MarketData, Interval


class Backfiller:
    """Cold-start REST backfill of candles + funding + OI. Idempotent (INSERT OR IGNORE on PK)."""

    def __init__(self, md: MarketData, store: Store, asset: str) -> None:
        # TODO
        ...

    def backfill_candles(self, interval: Interval, days: int) -> int:
        """Fetch last N days of candles for interval. Returns rows inserted (new only)."""
        # TODO
        ...

    def backfill_funding(self, days: int) -> int:
        # TODO
        ...

    def backfill_btc_eth(self, days: int) -> int:
        """Cross-asset regime needs BTC/ETH 1h candles. Source: Binance public REST."""
        # TODO
        ...

    def run(self, days: int) -> dict[str, int]:
        """Run all backfills. Returns {table: rows_inserted}."""
        # TODO
        ...
```

### 4.3 `src/indicators/`

```python
# === src/indicators/__init__.py ===
from .atr import atr, ATR
from .ema import ema, EMA
from .volume import rel_volume, volume_ma
from .structure import find_pivots, classify_structure, Pivot, StructureSnapshot
from .squeeze import bollinger_bands, keltner_channels, squeeze_state, SqueezeSnapshot
from .regime import Regime, classify, RegimeBreakdown


# === src/indicators/atr.py ===
from __future__ import annotations
from decimal import Decimal


def atr(highs: list[Decimal], lows: list[Decimal], closes: list[Decimal], period: int = 14) -> list[Decimal]:
    """Wilder ATR. Returns same-length list, first (period-1) values are None-as-NaN-equivalent (callers handle)."""
    # TODO
    ...


class ATR:
    """Stateful streaming ATR for live use (avoids recomputing on every bar)."""

    def __init__(self, period: int = 14) -> None:
        # TODO
        ...

    def update(self, high: Decimal, low: Decimal, close: Decimal) -> Decimal:
        """Push one bar. Returns current ATR."""
        # TODO
        ...

    @property
    def value(self) -> Decimal:
        # TODO
        ...


# === src/indicators/ema.py ===
from __future__ import annotations
from decimal import Decimal


def ema(values: list[Decimal], period: int) -> list[Decimal]:
    """Standard EMA. Returns same-length list."""
    # TODO
    ...


class EMA:
    """Stateful streaming EMA."""

    def __init__(self, period: int) -> None:
        # TODO
        ...

    def update(self, value: Decimal) -> Decimal:
        # TODO
        ...

    @property
    def value(self) -> Decimal:
        # TODO
        ...


# === src/indicators/volume.py ===
from __future__ import annotations
from decimal import Decimal


def volume_ma(volumes: list[Decimal], period: int) -> list[Decimal]:
    """Simple MA of volume."""
    # TODO
    ...


def rel_volume(volumes: list[Decimal], lookback: int = 50) -> Decimal:
    """volumes[-1] / median(volumes[-lookback:-1]). Used as confirmation filter."""
    # TODO
    ...


# === src/indicators/structure.py ===
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

PivotKind = Literal["HH", "HL", "LH", "LL"]


@dataclass(frozen=True)
class Pivot:
    ts_ms: int
    price: Decimal
    kind: PivotKind


@dataclass(frozen=True)
class StructureSnapshot:
    last_pivots: list[Pivot]
    is_bullish_structure: bool
    is_bearish_structure: bool
    last_swing_low: Decimal
    last_swing_high: Decimal


def find_pivots(highs: list[Decimal], lows: list[Decimal], left: int = 3, right: int = 3) -> list[Pivot]:
    """Locate confirmed pivot highs/lows using left/right bar windows."""
    # TODO
    ...


def classify_structure(pivots: list[Pivot]) -> StructureSnapshot:
    """Classify last 5 pivots into bullish/bearish/none."""
    # TODO
    ...


# === src/indicators/squeeze.py ===
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class SqueezeSnapshot:
    in_squeeze: bool
    squeeze_bars: int           # consecutive bars currently in squeeze
    just_released: bool         # this bar exited a squeeze of >= min_bars
    released_direction: str     # "up" | "down" | "none"
    bb_width: Decimal


def bollinger_bands(closes: list[Decimal], period: int = 20, mult: float = 2.0) -> tuple[list[Decimal], list[Decimal], list[Decimal]]:
    """Returns (upper, middle, lower)."""
    # TODO
    ...


def keltner_channels(highs: list[Decimal], lows: list[Decimal], closes: list[Decimal], period: int = 20, mult: float = 1.5) -> tuple[list[Decimal], list[Decimal], list[Decimal]]:
    """Returns (upper, middle, lower)."""
    # TODO
    ...


def squeeze_state(closes: list[Decimal], highs: list[Decimal], lows: list[Decimal],
                  bb_period: int = 20, kc_period: int = 20, min_release_bars: int = 6) -> SqueezeSnapshot:
    """Compute current squeeze state on the last bar."""
    # TODO
    ...


# === src/indicators/regime.py ===
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum


class Regime(str, Enum):
    STRONG_BULL = "STRONG_BULL"
    BULL = "BULL"
    CHOP = "CHOP"
    BEAR = "BEAR"
    RISK_OFF = "RISK_OFF"


@dataclass(frozen=True)
class RegimeBreakdown:
    regime: Regime
    composite: float        # 0-100
    structure: float        # 0-100
    btc_alignment: float    # 0-100
    vol_expansion: float    # 0-100
    buyback: float          # 0-100


def structure_score(snap, cfg) -> float:
    """0-100 from EMA stack, HH/HL pivot count, distance above swing low, no 4h break-down."""
    # TODO
    ...


def btc_alignment_score(snap, cfg) -> float:
    """0-100 from BTC EMA stack, ETH EMA stack, BTC 24h momentum, BTC realized-vol expanding."""
    # TODO
    ...


def vol_expansion_score(snap, cfg) -> float:
    """0-100 from squeeze tightness (low BB width percentile) and just-released flag."""
    # TODO
    ...


def buyback_score(snap, cfg) -> float:
    """0-100 from 7d HYPE buyback flow vs 30d median. Capped contribution = 10% of composite."""
    # TODO
    ...


def classify(snap, cfg) -> RegimeBreakdown:
    """Apply weights, check RISK_OFF hard overrides, return regime + breakdown."""
    # TODO
    ...
```

### 4.4 `src/signals/`

```python
# === src/signals/__init__.py ===
from .long_signal import LongSignal
from .short_signal import ShortSignal
from .filters import parabolic_block_long, spread_ok, depth_ok, funding_ok


# === src/signals/long_signal.py ===
from __future__ import annotations
from dataclasses import dataclass
from typing import Optional
from ..indicators.regime import Regime


@dataclass(frozen=True)
class SignalDecision:
    fire: bool
    side: Optional[str]       # "long" | "short" | None
    reason: str               # human-readable; on fire=False this is the gate that failed
    rules_passed: list[str]
    rules_failed: list[str]
    extra: dict               # raw indicator values for journal


class LongSignal:
    """Evaluates the 10 long-entry rules (parabolic block, vol budget, regime, EMA stack,
    squeeze release, rel-vol, structure, funding, OI, spread/depth) in order. Short-circuits on first fail."""

    def __init__(self, cfg) -> None:
        # TODO
        ...

    def check(self, snap, regime: Regime, vol_budget) -> SignalDecision:
        # TODO
        ...


# === src/signals/short_signal.py ===
from __future__ import annotations
from ..indicators.regime import Regime
from .long_signal import SignalDecision


class ShortSignal:
    """Stricter short rules. Hard-disabled in STRONG_BULL/BULL. Requires higher rel-vol,
    bearish BTC, structure breakdown, buyback flow waning, no positive catalyst flag."""

    def __init__(self, cfg) -> None:
        # TODO
        ...

    def check(self, snap, regime: Regime, vol_budget) -> SignalDecision:
        # TODO
        ...


# === src/signals/filters.py ===
from __future__ import annotations


def parabolic_block_long(snap, cfg) -> bool:
    """True = blocked. Triggers if price > 8% above 1h EMA20, >15% above 1h EMA50,
    or 5m rose >6% in last 12 bars."""
    # TODO
    ...


def spread_ok(snap, cfg) -> bool:
    """spread_bps <= cfg.filters.spread_bps_max."""
    # TODO
    ...


def depth_ok(snap, planned_size, cfg) -> bool:
    """Top-5 same-side depth >= cfg.filters.depth_top5_mult * planned_size."""
    # TODO
    ...


def funding_ok(snap, side: str, cfg) -> bool:
    """Long: funding < +0.05%/8h. Short: funding >= 0."""
    # TODO
    ...
```

### 4.5 `src/risk/`

```python
# === src/risk/__init__.py ===
from .sizing import size_from_risk, cap_by_leverage
from .caps import RiskCaps
from .vol_budget import VolBudget
from .kill_switch import KillSwitch
from .circuit import Circuit


# === src/risk/sizing.py ===
from __future__ import annotations
from decimal import Decimal


def size_from_risk(equity: Decimal, risk_pct: float, stop_distance: Decimal, entry_price: Decimal) -> Decimal:
    """size = (equity * risk_pct) / stop_distance. Returned in base-asset units (HYPE)."""
    # TODO
    ...


def cap_by_leverage(size: Decimal, mid_price: Decimal, max_leverage: float, equity: Decimal) -> Decimal:
    """If size * mid > equity * max_leverage, shrink to fit. Returns the (possibly-reduced) size."""
    # TODO
    ...


# === src/risk/caps.py ===
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class TodayStats:
    day_pnl: Decimal
    day_loss_pct: float
    week_loss_pct: float
    consec_losses: int
    trades_24h: int
    last_entry_ts_ms: int
    open_position: bool


class RiskCaps:
    """Pre-trade gating. Reads stats, returns (allowed, reason) for proposed entry."""

    def __init__(self, cfg) -> None:
        # TODO
        ...

    def can_open_new(self, side: str, equity: Decimal, stats: TodayStats) -> tuple[bool, str]:
        """Checks: open count, daily loss, weekly loss, consec losses, trades/24h, min-gap, leverage."""
        # TODO
        ...


# === src/risk/vol_budget.py ===
from __future__ import annotations
from datetime import date


class VolBudget:
    """Daily ATR-weighted risk budget. Resets at UTC midnight.

    contribution = risk_pct * (ATR_5m / median_ATR_30d)
    Block new entries when sum(contributions) > cap (default 3.0).
    """

    def __init__(self, cap: float, store=None) -> None:
        # TODO: load today's used from store on init (crash-safe)
        ...

    def maybe_reset(self) -> None:
        """Reset used to 0 if UTC date has advanced. Persist to store."""
        # TODO
        ...

    def can_take(self, proposed_risk_pct: float, current_atr_norm: float) -> tuple[bool, float]:
        """Returns (allowed, would-be contribution)."""
        # TODO
        ...

    def commit(self, contribution: float) -> None:
        """Record an actually-placed entry. Persist to store."""
        # TODO
        ...

    @property
    def utilization(self) -> float:
        """used / cap, range [0, 1+]."""
        # TODO
        ...


# === src/risk/kill_switch.py ===
from __future__ import annotations
from typing import Optional


class KillSwitch:
    """Per-tick safety checks. Any tripped → engine refuses new entries; persistent → HALT/PANIC."""

    def __init__(self, cfg) -> None:
        # TODO
        ...

    def check_spread(self, book) -> bool:
        """True = ok."""
        # TODO
        ...

    def check_slippage_estimate(self, book, planned_size) -> bool:
        # TODO
        ...

    def check_api_latency(self, last_rest_latency_ms: int) -> bool:
        # TODO
        ...

    def check_ws_age(self, ws_age_s: float) -> bool:
        # TODO
        ...

    def check_price_gap(self, recent_1m_closes) -> bool:
        """True if last 1m move <= cfg.max_gap_pct."""
        # TODO
        ...

    def any_tripped(self, ctx) -> Optional[str]:
        """Returns first tripped check name, or None."""
        # TODO
        ...


# === src/risk/circuit.py ===
from __future__ import annotations
from ..bot.state import BotState


class Circuit:
    """Owns the state machine. All state transitions go through here so they're logged + persisted."""

    def __init__(self, store, alerts) -> None:
        # TODO: load latest state from store; default BOOT
        ...

    @property
    def state(self) -> BotState:
        # TODO
        ...

    def transition(self, new_state: BotState, reason: str) -> None:
        """Validate transition is legal, persist to bot_state table, alert."""
        # TODO
        ...

    def on_loss(self, r_multiple: float) -> None:
        """Update consec_losses counter; trigger COOLDOWN if cap hit."""
        # TODO
        ...

    def on_daily_loss_breach(self) -> None:
        """Force HALT until next UTC day."""
        # TODO
        ...

    def on_kill_switch(self, name: str) -> None:
        """One-tick → COOLDOWN. Persistent → HALT."""
        # TODO
        ...

    def allowed_actions(self) -> set[str]:
        """{"read", "enter", "manage", "cancel"} subset for current state."""
        # TODO
        ...
```

### 4.6 `src/execution/`

```python
# === src/execution/__init__.py ===
from .engine import Engine
from .stops import compute_long_stop, compute_short_stop, move_to_breakeven, trail_stop
from .tp import TPLadder
from .reconcile import Reconciler, ReconcileReport


# === src/execution/engine.py ===
from __future__ import annotations
import asyncio


class Engine:
    """Main loop. Subscribes to candle_close events from WSFeed and runs signal → risk → order."""

    def __init__(self, client, store, account, orders, market_data, ws_feed,
                 circuit, risk_caps, vol_budget, kill_switch,
                 long_signal, short_signal, reconciler, alerts, cfg) -> None:
        # TODO
        ...

    async def boot(self) -> None:
        """validate_env → connect → sync → start ws → warm → READY."""
        # TODO
        ...

    async def sync(self) -> None:
        """Full reconcile, load BotState from store, transition to READY if clean."""
        # TODO
        ...

    async def on_bar_close(self, bar) -> None:
        """Event handler invoked when WSFeed delivers a closed 5m bar."""
        # TODO
        ...

    async def manage_open_position(self, position, snap) -> None:
        """Move-to-BE after TP1, trail after TP2, enforce time stop, react to regime flip."""
        # TODO
        ...

    async def place_long(self, signal, snap, regime) -> None:
        """Size, preflight, market_buy, place SL + TP ladder, journal."""
        # TODO
        ...

    async def place_short(self, signal, snap, regime) -> None:
        """Same as place_long with stricter sizing + ladder."""
        # TODO
        ...

    async def run_forever(self) -> None:
        """Top-level loop. Catches unhandled exceptions → PANIC."""
        # TODO
        ...


# === src/execution/stops.py ===
from __future__ import annotations
from decimal import Decimal


def compute_long_stop(entry: Decimal, atr: Decimal, mult: float = 1.5) -> Decimal:
    """entry - mult * atr."""
    # TODO
    ...


def compute_short_stop(entry: Decimal, atr: Decimal, mult: float = 1.2) -> Decimal:
    """entry + mult * atr (tighter than long)."""
    # TODO
    ...


def move_to_breakeven(orders, position, current_stop_oid: int) -> int:
    """Cancel current stop, replace with new stop at position.entry_price. Returns new oid."""
    # TODO
    ...


def trail_stop(orders, position, atr: Decimal, mult: float, highest_close: Decimal, current_stop_oid: int) -> int:
    """Move stop to highest_close - mult * atr if that's tighter than current. Returns new oid."""
    # TODO
    ...


# === src/execution/tp.py ===
from __future__ import annotations
from decimal import Decimal
from ..exchange.orders import TPLevel


class TPLadder:
    """Builds + places partial-take-profit reduce-only limit ladder."""

    def __init__(self, cfg) -> None:
        # TODO
        ...

    def build_long(self, entry: Decimal, stop: Decimal, atr: Decimal) -> list[TPLevel]:
        """Compute TP price = entry + R * (entry - stop), per cfg.stops.long_tp."""
        # TODO
        ...

    def build_short(self, entry: Decimal, stop: Decimal, atr: Decimal) -> list[TPLevel]:
        # TODO
        ...

    def apply(self, orders, levels: list[TPLevel], total_size: Decimal, opposite_side: str) -> list:
        """Place each level as reduce-only limit. Returns list of OrderRef."""
        # TODO
        ...


# === src/execution/reconcile.py ===
from __future__ import annotations
from dataclasses import dataclass


@dataclass(frozen=True)
class ReconcileReport:
    positions_matched: bool
    orders_matched: bool
    discrepancies: list[str]
    actions_taken: list[str]


class Reconciler:
    """Compare local state ↔ exchange truth. Exchange always wins. Adjusts local state silently
    on minor diff; transitions to HALT on unfixable divergence (e.g., position exists but no SL)."""

    def __init__(self, account, orders, store, circuit, asset: str) -> None:
        # TODO
        ...

    def reconcile_positions(self) -> ReconcileReport:
        # TODO
        ...

    def reconcile_orders(self) -> ReconcileReport:
        # TODO
        ...

    def full_reconcile(self) -> ReconcileReport:
        """Both, plus check: every open position has a live SL order. Else HALT."""
        # TODO
        ...
```

### 4.7 `src/journal/`

```python
# === src/journal/__init__.py ===
from .trade_log import TradeLog
from .metrics import (
    profit_factor, win_rate, avg_win_loss, max_drawdown, sharpe, sortino,
    r_distribution, metrics_snapshot,
)


# === src/journal/trade_log.py ===
from __future__ import annotations
from decimal import Decimal


class TradeLog:
    """Append-only trade-event log. Every entry/exit/skip/partial recorded with full snapshot."""

    def __init__(self, store) -> None:
        # TODO
        ...

    def record_entry(self, fill, signal_decision, snapshot, regime_breakdown, risk_pct: float, vol_contrib: float) -> int:
        """Returns trade_id."""
        # TODO
        ...

    def record_partial_fill(self, trade_id: int, partial_fill, reason: str) -> None:
        # TODO
        ...

    def record_exit(self, trade_id: int, exit_fill, reason: str, r_multiple: float, slippage_bps: float) -> None:
        # TODO
        ...

    def record_skip(self, signal_decision, snapshot, reason: str) -> None:
        # TODO
        ...

    def record_stop_moved(self, trade_id: int, old_stop: Decimal, new_stop: Decimal, reason: str) -> None:
        # TODO
        ...


# === src/journal/metrics.py ===
from __future__ import annotations
from ..data.store import MetricsSnapshot


def profit_factor(trades: list[dict]) -> float:
    """sum(wins) / abs(sum(losses)). Inf if no losses."""
    # TODO
    ...


def win_rate(trades: list[dict]) -> float: ...                              # TODO
def avg_win_loss(trades: list[dict]) -> tuple[float, float]: ...            # TODO returns (avg_win_r, avg_loss_r)
def max_drawdown(equity_curve: list[float]) -> float: ...                   # TODO peak-to-trough %
def sharpe(returns: list[float], periods_per_year: int) -> float: ...       # TODO
def sortino(returns: list[float], periods_per_year: int) -> float: ...      # TODO
def r_distribution(trades: list[dict]) -> list[float]: ...                  # TODO list of R-multiples

def metrics_snapshot(trades: list[dict], equity_curve: list[float], window: str) -> MetricsSnapshot:
    """Aggregate all metrics into one snapshot row for storage."""
    # TODO
    ...
```

### 4.8 `src/telemetry/`

```python
# === src/telemetry/__init__.py ===
from .alerts import TelegramAlerts
from .heartbeat import Heartbeat
from .logger import get_logger, configure_logging, new_error_id


# === src/telemetry/logger.py ===
from __future__ import annotations
from pathlib import Path
import structlog


def configure_logging(level: str, log_dir: Path, retention_days: int) -> None:
    """JSON logs, rotation 50MB / 14 files, retention by age. Each record carries: ts, level,
    event, error_id (if any), trace_id, boot_id, module, line."""
    # TODO
    ...


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Module-scoped bound logger."""
    # TODO
    ...


def new_error_id() -> str:
    """Generate short ULID-style id attached to error records + Telegram alerts so a user can grep."""
    # TODO
    ...


# === src/telemetry/alerts.py ===
from __future__ import annotations
from typing import Literal

Level = Literal["INFO", "WARN", "ERROR", "CRITICAL"]


class TelegramAlerts:
    """Outbound Telegram + inbound command handling. Auth-gated by allowed user id list."""

    def __init__(self, bot_token: str, allowed_user_ids: list[int], chat_id: int) -> None:
        # TODO
        ...

    async def send(self, text: str, level: Level = "INFO") -> None:
        """Rate-limited (drops duplicates within 60s)."""
        # TODO
        ...

    async def notify_entry(self, trade_row: dict) -> None: ...      # TODO
    async def notify_exit(self, trade_row: dict, r: float) -> None: ...  # TODO
    async def notify_halt(self, reason: str) -> None: ...           # TODO
    async def notify_panic(self, reason: str, error_id: str) -> None: ...  # TODO
    async def notify_heartbeat(self, summary: dict) -> None: ...    # TODO

    async def run_command_loop(self, command_router) -> None:
        """Long-poll incoming commands. Route to /status /halt /flatten /resume /regime /pf /risk /positions."""
        # TODO
        ...


# === src/telemetry/heartbeat.py ===
from __future__ import annotations
import time


class Heartbeat:
    """Writes a 'last alive' timestamp every N seconds. healthcheck.py reads it."""

    def __init__(self, path, interval_s: int = 30) -> None:
        # TODO
        ...

    def tick(self) -> None:
        # TODO
        ...

    def last_age_s(self) -> float:
        # TODO
        ...

    def is_alive(self, max_age_s: int = 90) -> bool:
        # TODO
        ...


def main() -> int:
    """CLI entrypoint used by Docker HEALTHCHECK. Exits 0 if alive, 1 if stale."""
    # TODO
    ...
```

### 4.9 `src/backtest/`

```python
# === src/backtest/__init__.py ===
from .engine import Backtest, BacktestResult
from .costs import CostsConfig, slippage_model, dynamic_size_from_atr
from .walk_forward import WalkForward, WFReport


# === src/backtest/engine.py ===
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import vectorbt as vbt


@dataclass(frozen=True)
class BacktestResult:
    portfolio: "vbt.Portfolio"
    metrics: dict          # PF, DD, Sharpe, Sortino, win%, etc.
    metrics_by_regime: dict[str, dict]
    metrics_by_side: dict[str, dict]
    is_oos_split: tuple[dict, dict]   # if applicable


class Backtest:
    """Wraps vectorbt with our cost model + regime classifier + signal series.

    Same indicator + signal code as live (imported, not duplicated)."""

    def __init__(self, cfg_path: Path) -> None:
        # TODO
        ...

    def run(self, db_path: Path, start_ms: int, end_ms: int, costs: "CostsConfig") -> BacktestResult:
        # TODO
        ...

    def compare_configs(self, configs: list[Path], db_path: Path, start_ms: int, end_ms: int,
                        costs: "CostsConfig") -> dict[str, BacktestResult]:
        """Run A (long-only), B (long-biased + conservative shorts), C (symmetric)."""
        # TODO
        ...


# === src/backtest/vbt_signals.py ===
from __future__ import annotations


def build_features(candles, cfg) -> dict:
    """Vectorized: EMAs, ATR, BB, KC, vol-MA, structure flags, BTC/ETH alignment, funding, OI."""
    # TODO
    ...


def classify_series(features: dict, cfg) -> "list":
    """Series of Regime per bar. Uses same regime.classify() applied row-wise (or vectorized port)."""
    # TODO
    ...


def long_signal_series(features: dict, regime_series, cfg) -> tuple:
    """Returns (entries, exits) bool series for vbt.Portfolio.from_signals."""
    # TODO
    ...


def short_signal_series(features: dict, regime_series, cfg) -> tuple:
    # TODO
    ...


# === src/backtest/costs.py ===
from __future__ import annotations
from dataclasses import dataclass


@dataclass(frozen=True)
class CostsConfig:
    taker_fee_bps: float = 3.5
    maker_fee_bps: float = 0.0     # ignored in backtest; we're taker on breakouts
    base_slippage_bps: float = 2.0
    spread_bps: float = 1.0
    funding_enabled: bool = True


def slippage_model(features: dict, costs: CostsConfig):
    """Per-bar slippage = max(base, 0.5 * (size / top5_depth_usd) * 100 bps)."""
    # TODO
    ...


def dynamic_size_from_atr(features: dict, regime_series, cfg):
    """Vectorized version of risk_pct[regime] * equity / (1.5 * ATR)."""
    # TODO
    ...


# === src/backtest/walk_forward.py ===
from __future__ import annotations
from dataclasses import dataclass


@dataclass(frozen=True)
class WFReport:
    is_metrics: list[dict]
    oos_metrics: list[dict]
    is_oos_pf_ratio: float
    oos_pf_median: float
    oos_dd_max: float


class WalkForward:
    """Rolling 6m IS / advance 1m. Re-evaluate on each window."""

    def __init__(self, cfg) -> None:
        # TODO
        ...

    def run(self, db_path, start_ms: int, end_ms: int, train_months: int = 6, test_months: int = 1) -> WFReport:
        # TODO
        ...
```

### 4.10 `src/dashboard/`

```python
# === src/dashboard/app.py ===
import streamlit as st


def main() -> None:
    """Streamlit entrypoint. Configures sidebar nav + delegates to pages/."""
    # TODO: st.set_page_config, sidebar nav, mount pages
    ...


if __name__ == "__main__":
    main()


# === src/dashboard/components.py ===
import streamlit as st


def metric_card(label: str, value, delta=None) -> None: ...     # TODO
def equity_chart(equity_curve) -> None: ...                     # TODO
def trades_table(trades: list[dict]) -> None: ...               # TODO
def regime_strip(regime_history: list) -> None: ...             # TODO horizontal bar of regime over time
def vol_budget_meter(used: float, cap: float) -> None: ...      # TODO gauge
def state_machine_badge(state: str) -> None: ...                # TODO colored chip
def r_histogram(r_values: list[float]) -> None: ...             # TODO


# === src/dashboard/pages/1_live.py ===
import streamlit as st


def render() -> None:
    """LIVE: equity, open position card, current regime + sub-scores, vol budget meter,
    last signal decision, current state machine badge, WS lag, last reconcile."""
    # TODO
    ...


# === src/dashboard/pages/2_backtest.py ===
import streamlit as st


def render() -> None:
    """BACKTEST: config selector (A/B/C), date range, run button. On run:
    show equity curves overlaid, PF table, walk-forward IS/OOS split, MC bootstrap fan."""
    # TODO
    ...


# === src/dashboard/pages/3_journal.py ===
import streamlit as st


def render() -> None:
    """JOURNAL: filterable table of every trade with full snapshot expandable on click.
    Filters: side, regime, date, R range. Export CSV button."""
    # TODO
    ...


# === src/dashboard/pages/4_metrics.py ===
import streamlit as st


def render() -> None:
    """METRICS: rolling 7d/30d/all PF, win%, avg win/loss R, DD curve, Sharpe/Sortino,
    fee+funding impact as % of gross. Split by side + regime."""
    # TODO
    ...


# === src/dashboard/pages/5_settings.py ===
import streamlit as st


def render() -> None:
    """SETTINGS: read-only view of active strategy.yaml + settings.yaml, version, last reload ts.
    Editing is via redeploy — dashboard never writes config."""
    # TODO
    ...


# === src/dashboard/pages/6_system_health.py ===
import streamlit as st


def render() -> None:
    """SYSTEM HEALTH: WS lag, REST latency p50/p95, last reconcile result,
    heartbeat age, container uptime, state machine + recent transitions,
    db size, log size, recent error_ids."""
    # TODO
    ...
```

### 4.11 `src/bot/`

```python
# === src/bot/__init__.py ===
from .state import BotState
from .startup import boot, validate_env, connect_hl, sync_state, warm_indicators


# === src/bot/state.py ===
from __future__ import annotations
from enum import Enum


class BotState(str, Enum):
    BOOT = "BOOT"
    SYNC = "SYNC"
    READY = "READY"
    TRADE = "TRADE"
    COOLDOWN = "COOLDOWN"
    HALT = "HALT"
    PANIC = "PANIC"


LEGAL_TRANSITIONS: dict[BotState, set[BotState]] = {
    BotState.BOOT:     {BotState.SYNC, BotState.PANIC},
    BotState.SYNC:     {BotState.READY, BotState.HALT, BotState.PANIC},
    BotState.READY:    {BotState.TRADE, BotState.COOLDOWN, BotState.HALT, BotState.PANIC},
    BotState.TRADE:    {BotState.READY, BotState.COOLDOWN, BotState.HALT, BotState.PANIC},
    BotState.COOLDOWN: {BotState.READY, BotState.HALT, BotState.PANIC},
    BotState.HALT:     {BotState.SYNC, BotState.PANIC},      # only via /resume
    BotState.PANIC:    set(),                                 # terminal; requires redeploy
}


# === src/bot/startup.py ===
from __future__ import annotations
from dataclasses import dataclass


@dataclass(frozen=True)
class EnvReport:
    ok: bool
    missing: list[str]
    warnings: list[str]


@dataclass(frozen=True)
class SyncReport:
    positions_matched: bool
    orders_matched: bool
    journal_loaded: bool
    last_state: str


def validate_env() -> EnvReport:
    """Check required env vars, signature roundtrip, NTP drift, db writable, log dir writable."""
    # TODO
    ...


def connect_hl(cfg) -> "HyperliquidClient":  # type: ignore[name-defined]
    """Build client, verify auth via cheap call. Retry 3x with backoff."""
    # TODO
    ...


def sync_state(client, store) -> SyncReport:
    """Pull positions + orders from exchange, reconcile, load last bot_state."""
    # TODO
    ...


def warm_indicators(store, cfg) -> dict:
    """Load last N candles from store, prime EMA/ATR caches, return indicator state dict."""
    # TODO
    ...


async def boot(cfg) -> "Engine":  # type: ignore[name-defined]
    """End-to-end boot sequence. Returns ready Engine or raises (→ container exits non-zero)."""
    # TODO
    ...
```

### 4.12 `src/cli/`

```python
# === src/cli/run_live.py ===
"""Entrypoint: production mainnet. Used as Docker ENTRYPOINT for engine container."""
import asyncio


def main() -> int:
    """Load cfg, configure logging, run boot(), engine.run_forever(). PANIC → exit 1."""
    # TODO
    ...


if __name__ == "__main__":
    raise SystemExit(main())


# === src/cli/run_paper.py ===
"""Entrypoint: testnet paper-trading. Same code as run_live, mode=testnet."""
import asyncio


def main() -> int:
    # TODO
    ...


if __name__ == "__main__":
    raise SystemExit(main())


# === src/cli/run_backtest.py ===
"""Entrypoint: run vectorbt backtest from CLI. Writes results + metrics back to SQLite."""
import argparse


def main() -> int:
    # TODO: --config, --start, --end, --configs A,B,C, --walk-forward
    ...


if __name__ == "__main__":
    raise SystemExit(main())
```

---

## 5. SQLite schema

Single file: `data/hype.db`. WAL mode, `foreign_keys=ON`, `busy_timeout=5000`. All timestamps are integer ms epoch UTC. All prices/sizes are `TEXT` (Decimal serialization) to avoid float drift.

```sql
-- =============================================================
-- migrations/001_initial_schema.sql
-- Schema version: 1
-- =============================================================

CREATE TABLE schema_migrations (
    version     INTEGER PRIMARY KEY,
    applied_ts  INTEGER NOT NULL
);

-- Market data --------------------------------------------------

CREATE TABLE candles (
    asset       TEXT    NOT NULL,
    interval    TEXT    NOT NULL,
    open_ts_ms  INTEGER NOT NULL,
    o           TEXT    NOT NULL,
    h           TEXT    NOT NULL,
    l           TEXT    NOT NULL,
    c           TEXT    NOT NULL,
    v           TEXT    NOT NULL,
    PRIMARY KEY (asset, interval, open_ts_ms)
);
CREATE INDEX idx_candles_asset_interval_ts ON candles(asset, interval, open_ts_ms);

CREATE TABLE funding (
    asset   TEXT    NOT NULL,
    ts_ms   INTEGER NOT NULL,
    rate    TEXT    NOT NULL,
    PRIMARY KEY (asset, ts_ms)
);

CREATE TABLE open_interest (
    asset   TEXT    NOT NULL,
    ts_ms   INTEGER NOT NULL,
    oi      TEXT    NOT NULL,
    PRIMARY KEY (asset, ts_ms)
);

-- Trade lifecycle ----------------------------------------------

CREATE TABLE trades (
    trade_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    asset           TEXT    NOT NULL,
    side            TEXT    NOT NULL CHECK (side IN ('long', 'short')),
    entry_ts_ms     INTEGER NOT NULL,
    entry_price     TEXT    NOT NULL,
    entry_size      TEXT    NOT NULL,
    entry_cloid     TEXT    NOT NULL,
    stop_price      TEXT    NOT NULL,
    regime          TEXT    NOT NULL,
    risk_pct        REAL    NOT NULL,
    vol_contrib     REAL    NOT NULL,
    snapshot_json   TEXT    NOT NULL,         -- full input snapshot at entry
    exit_ts_ms      INTEGER,
    exit_price      TEXT,
    exit_reason     TEXT,
    realized_pnl    TEXT,
    r_multiple      REAL,
    slippage_bps    REAL,
    fees_paid       TEXT,
    funding_paid    TEXT,
    boot_id         TEXT    NOT NULL          -- ties trade to a specific engine run
);
CREATE INDEX idx_trades_entry_ts ON trades(entry_ts_ms);
CREATE INDEX idx_trades_exit_ts  ON trades(exit_ts_ms);

CREATE TABLE positions (
    asset           TEXT    PRIMARY KEY,       -- only one row per asset (single-position invariant)
    side            TEXT,                      -- NULL = flat
    size            TEXT,
    entry_price     TEXT,
    entry_ts_ms     INTEGER,
    current_stop    TEXT,
    stop_oid        INTEGER,
    open_trade_id   INTEGER REFERENCES trades(trade_id),
    last_synced_ms  INTEGER NOT NULL
);

CREATE TABLE orders (
    oid             INTEGER PRIMARY KEY,
    cloid           TEXT    NOT NULL UNIQUE,
    asset           TEXT    NOT NULL,
    side            TEXT    NOT NULL,
    kind            TEXT    NOT NULL,         -- 'market' | 'limit' | 'trigger_sl' | 'trigger_tp'
    size            TEXT    NOT NULL,
    price           TEXT,
    trigger_price   TEXT,
    reduce_only     INTEGER NOT NULL,
    status          TEXT    NOT NULL,         -- 'open' | 'filled' | 'cancelled' | 'rejected'
    created_ts_ms   INTEGER NOT NULL,
    updated_ts_ms   INTEGER NOT NULL,
    trade_id        INTEGER REFERENCES trades(trade_id)
);
CREATE INDEX idx_orders_status ON orders(status);
CREATE INDEX idx_orders_cloid  ON orders(cloid);

-- Ops / observability ------------------------------------------

CREATE TABLE journal (
    journal_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms           INTEGER NOT NULL,
    boot_id         TEXT    NOT NULL,
    event           TEXT    NOT NULL,         -- 'entry'|'exit'|'skip'|'partial'|'stop_moved'|'reconcile'|'transition'
    side            TEXT,
    reason          TEXT    NOT NULL,
    snapshot_json   TEXT    NOT NULL,
    risk_pct        REAL,
    r_multiple      REAL,
    slippage_bps    REAL,
    error_id        TEXT,
    trade_id        INTEGER REFERENCES trades(trade_id)
);
CREATE INDEX idx_journal_ts    ON journal(ts_ms);
CREATE INDEX idx_journal_event ON journal(event);

CREATE TABLE metrics (
    ts_ms       INTEGER NOT NULL,
    window      TEXT    NOT NULL,             -- '7d' | '30d' | 'all'
    pf          REAL    NOT NULL,
    win_rate    REAL    NOT NULL,
    avg_win_r   REAL    NOT NULL,
    avg_loss_r  REAL    NOT NULL,
    max_dd      REAL    NOT NULL,
    sharpe      REAL    NOT NULL,
    sortino     REAL    NOT NULL,
    trades      INTEGER NOT NULL,
    PRIMARY KEY (ts_ms, window)
);

CREATE TABLE regime_history (
    ts_ms          INTEGER PRIMARY KEY,
    regime         TEXT    NOT NULL,
    composite      REAL    NOT NULL,
    structure      REAL    NOT NULL,
    btc_alignment  REAL    NOT NULL,
    vol_expansion  REAL    NOT NULL,
    buyback        REAL    NOT NULL
);

CREATE TABLE risk_events (
    event_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms          INTEGER NOT NULL,
    kind           TEXT    NOT NULL,          -- 'vol_budget_exhausted' | 'daily_loss' | 'kill_switch:spread' | ...
    detail_json    TEXT    NOT NULL,
    error_id       TEXT
);
CREATE INDEX idx_risk_events_ts ON risk_events(ts_ms);

CREATE TABLE bot_state (
    state_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms       INTEGER NOT NULL,
    state       TEXT    NOT NULL,             -- BOOT|SYNC|READY|TRADE|COOLDOWN|HALT|PANIC
    reason      TEXT    NOT NULL,
    boot_id     TEXT    NOT NULL
);
CREATE INDEX idx_bot_state_ts ON bot_state(ts_ms);

-- Vol budget (crash-safe; one row per UTC day) -----------------

CREATE TABLE vol_budget_daily (
    day_utc     TEXT    PRIMARY KEY,          -- 'YYYY-MM-DD'
    used        REAL    NOT NULL DEFAULT 0,
    last_update INTEGER NOT NULL
);
```

---

## 6. Logging standard

- **Format:** JSON, one record per line. Stdout (captured by Docker) + rotated file.
- **Library:** `structlog` over stdlib `logging`.
- **Record fields:** `ts`, `level`, `event`, `module`, `line`, `boot_id`, `trace_id`, `error_id`, plus arbitrary kwargs.
- **Rotation:** size-based, 50 MB per file, 14 files retained.
- **Retention:** 30 days by age; older files deleted by container's nightly housekeeping (cron in compose).
- **Error IDs:** every `level >= ERROR` record gets a ULID-style `error_id`. Telegram alerts on errors include the id so a user can grep:
  ```
  docker compose logs engine | grep err_01HZ...
  ```
- **Trace IDs:** every bar-close handler invocation gets a fresh `trace_id`, propagated through signal → risk → order calls, so a single trade is one greppable thread.
- **No PII, no secrets in logs.** API secret never logged. Wallet address logged once at boot.

---

## 7. Testing strategy

| Layer | Location | What it covers | Runs when |
|---|---|---|---|
| **Unit** | `tests/unit/` | Pure functions: indicators, sizing math, vol budget accounting, state-machine transition table, regime sub-scores against fixed inputs | every commit (CI) |
| **Integration** | `tests/integration/` | SQLite round-trip per table; mocked-HL engine cycle end-to-end; reconciler detects injected divergence; logger writes valid JSON | every commit |
| **Replay** | `tests/replay/` | Historical vol-cascade day replayed bar-by-bar through full engine (mocked exchange). Asserts: vol budget halts entries after 1–2 trades, not 4. Asserts: parabolic filter rejects FOMO bars on a known parabolic 5m sequence | every commit |
| **Chaos** | `tests/chaos/` | WS connection drop → engine reconnects within backoff, no double-fills. API timeout 90s → transition to PANIC. Clock drift 5s → signing failure surfaced, PANIC. SIGTERM mid-order → idempotent retry, no orphan orders | nightly + pre-deploy |
| **Paper** | `tests/paper/` | Hyperliquid **testnet** smoke: bot boots, sees market, places + cancels a tiny test order, verifies fill journal correct | manual, before mainnet |

**Coverage gate:** `unit + integration` ≥ 80% line coverage for `src/risk/`, `src/execution/`, `src/indicators/`, `src/signals/`. Other modules best-effort.

**Property-based tests** (Hypothesis) on:
- `size_from_risk` — never returns >100% of equity, never NaN, scales linearly with risk_pct.
- `VolBudget` — `commit` is monotonic; `maybe_reset` is idempotent within a UTC day.
- `LEGAL_TRANSITIONS` — every reachable state has at least one outbound transition; PANIC is terminal.

**Mainnet gate (manual, in RUNBOOK.md):** must pass all of: unit + integration + replay green, chaos green, paper testnet ≥ 14 days with ≥ 20 trades and zero unhandled exceptions, backtest OOS PF ≥ 1.5.
