"""Execution planning engine.

Phase 1B Step 8 builds order lifecycle plans only. It never sends live orders.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, is_dataclass
from decimal import Decimal
from typing import Any, Literal

from ..exchange.orders import OrderManager, PlannedOrder, TPLevel
from ..policy.direction import authorize
from .stops import StopPlan, plan_stop, plan_trailing_stop
from .tp import TPLadder

SignalSide = Literal["long", "short"]
EntryType = Literal["market"]


class ExecutionRejected(ValueError):
    """Raised when a signal/risk bundle cannot become an execution plan."""


@dataclass(frozen=True)
class RiskDecision:
    """Minimal approved risk payload consumed by the execution planner."""

    approved: bool
    proposed_size: Decimal
    entry_price: Decimal
    atr: Decimal
    reason: str = "ok"
    snapshot: dict[str, Any] | None = None


@dataclass(frozen=True)
class PyramidPlan:
    """Parabolic management plan for already-profitable longs."""

    asset: str
    side: SignalSide
    eligible: bool
    add_size: Decimal
    max_exposure: Decimal
    trailing_stop: StopPlan | None
    reason_codes: tuple[str, ...]


@dataclass(frozen=True)
class ExecutionPlan:
    """A complete non-live order lifecycle plan."""

    asset: str
    side: SignalSide
    entry_type: EntryType
    proposed_size: Decimal
    stop_loss: StopPlan
    take_profit_plan: tuple[TPLevel, ...]
    reduce_only_exits: tuple[PlannedOrder, ...]
    reason_codes: tuple[str, ...]
    risk_snapshot: dict[str, Any]
    signal_snapshot: str
    planned_entry: PlannedOrder
    pyramid_plan: PyramidPlan | None = None
    live_trading_enabled: bool = False


class Engine:
    """Planning-only execution orchestrator.

    Constructor injection is kept for later runtime wiring, but Phase 1B only
    uses the local planning methods below.
    """

    def __init__(
        self,
        client: Any = None,
        store: Any = None,
        account: Any = None,
        orders: Any = None,
        market_data: Any = None,
        ws_feed: Any = None,
        circuit: Any = None,
        risk_caps: Any = None,
        vol_budget: Any = None,
        kill_switch: Any = None,
        long_signal: Any = None,
        short_signal: Any = None,
        reconciler: Any = None,
        alerts: Any = None,
        cfg: Any = None,
    ) -> None:
        self.client = client
        self.store = store
        self.account = account
        self.orders = orders
        self.market_data = market_data
        self.ws_feed = ws_feed
        self.circuit = circuit
        self.risk_caps = risk_caps
        self.vol_budget = vol_budget
        self.kill_switch = kill_switch
        self.long_signal = long_signal
        self.short_signal = short_signal
        self.reconciler = reconciler
        self.alerts = alerts
        self.cfg = cfg or {}
        self.state = "BOOT"

    def build_plan(
        self,
        signal: Any,
        risk_decision: Any,
        market_snapshot: Any | None = None,
        position_snapshot: Any | None = None,
    ) -> ExecutionPlan:
        """Convert an approved signal plus risk decision into a non-live plan."""

        if not bool(_get(signal, "fire", False)):
            raise ExecutionRejected(str(_get(signal, "invalidation_reason", "signal_not_fireable")))

        side = _get(signal, "side", None)
        if side not in ("long", "short"):
            raise ExecutionRejected("signal side must be long or short")

        if not _risk_approved(risk_decision):
            raise ExecutionRejected(_risk_reason(risk_decision))

        asset = str(_first_present(signal, market_snapshot, keys=("asset",), default="HYPE"))
        policy = authorize(asset, side, x_signal_active=_x_signal_active(signal))
        if not policy.allowed:
            raise ExecutionRejected(f"direction_policy:{policy.reason}")

        size = _risk_size(risk_decision)
        if size <= 0:
            raise ExecutionRejected("risk size must be positive")

        entry_price = _decimal(
            _first_present(market_snapshot, risk_decision, keys=("entry_price", "price"), default=None)
        )
        atr = _decimal(_first_present(market_snapshot, risk_decision, keys=("atr",), default=None))
        if entry_price <= 0 or atr <= 0:
            raise ExecutionRejected("entry_price and atr are required")

        stop_mult = float(_get(signal, "proposed_stop_atr_mult", 1.1 if side == "long" else 0.9))
        stop = plan_stop(asset, side, entry_price, atr, stop_mult)
        _reject_constitution_violations(side, stop.trigger_price, risk_decision, market_snapshot, position_snapshot)
        signal_tp = _signal_tp_levels(signal)
        tp_levels = tuple(
            TPLadder(self.cfg).build(
                side,
                entry_price,
                stop.trigger_price,
                crash_mode=bool(_get(signal, "crash_short", False)),
                levels=signal_tp,
            )
        )

        order_planner = _planner_for(asset, self.orders)
        entry_side = "buy" if side == "long" else "sell"
        exit_side = "sell" if side == "long" else "buy"
        planned_entry = order_planner.plan_market(
            entry_side,
            size,
            max_slippage_bps=_optional_int(_cfg(self.cfg, "max_slippage_bps", None, section="execution")),
        )
        stop_order = order_planner.plan_reduce_only_stop(exit_side, size, stop.trigger_price)
        tp_orders = tuple(order_planner.plan_tp_ladder(list(tp_levels), exit_side, size))
        pyramid = self._pyramid_plan(
            signal, risk_decision, market_snapshot, position_snapshot, asset, side, size, atr
        )

        reasons = [
            *_reason_codes(signal),
            f"risk:{_risk_reason(risk_decision)}",
            "entry:market",
            "exits:reduce_only_planned",
            "exchange_stop_required_future",
            "phase:planning_only",
            f"direction_policy:{policy.reason}",
        ]
        if bool(_get(signal, "crash_short", False)):
            reasons.append("crash_short_tp_plan")
        if pyramid is not None:
            reasons.extend(pyramid.reason_codes)

        return ExecutionPlan(
            asset=asset,
            side=side,
            entry_type="market",
            proposed_size=size,
            stop_loss=stop,
            take_profit_plan=tp_levels,
            reduce_only_exits=(stop_order, *tp_orders),
            reason_codes=tuple(dict.fromkeys(reasons)),
            risk_snapshot=_snapshot_dict(risk_decision),
            signal_snapshot=str(
                _get(signal, "snapshot_json", json.dumps(_snapshot_dict(signal), sort_keys=True, default=str))
            ),
            planned_entry=planned_entry,
            pyramid_plan=pyramid,
            live_trading_enabled=False,
        )

    def plan(
        self,
        signal: Any,
        risk_decision: Any,
        market_snapshot: Any | None = None,
        position_snapshot: Any | None = None,
    ) -> ExecutionPlan:
        """Alias for build_plan."""

        return self.build_plan(signal, risk_decision, market_snapshot, position_snapshot)

    def _pyramid_plan(
        self,
        signal: Any,
        risk_decision: Any,
        market_snapshot: Any | None,
        position_snapshot: Any | None,
        asset: str,
        side: SignalSide,
        size: Decimal,
        atr: Decimal,
    ) -> PyramidPlan | None:
        regime = str(_get(signal, "regime", ""))
        management_mode = bool(_get(signal, "parabolic_management_mode", False)) or regime == "PARABOLIC"
        if not management_mode:
            return None

        pos = position_snapshot or _get(market_snapshot, "position", None)
        original = _decimal(_first_present(pos, risk_decision, keys=("original_size", "size"), default=size))
        current = _decimal(_first_present(pos, risk_decision, keys=("current_size", "size"), default=size))
        max_exposure = original * Decimal("1.5")
        unrealized_r = float(
            _first_present(pos, market_snapshot, keys=("unrealized_r", "unrealized_profit_r"), default=0)
        )
        reference = _decimal(
            _first_present(
                pos,
                market_snapshot,
                keys=("highest_close", "current_price", "price", "entry_price"),
                default=0,
            )
        )

        if unrealized_r <= 1.0:
            return PyramidPlan(
                asset=asset,
                side=side,
                eligible=False,
                add_size=Decimal("0"),
                max_exposure=max_exposure,
                trailing_stop=None,
                reason_codes=("parabolic_management", "pyramid_blocked:profit_lte_1r"),
            )

        remaining_capacity = max(Decimal("0"), max_exposure - current)
        add_size = min(original * Decimal("0.25"), remaining_capacity)
        trailing = None
        if reference > 0:
            trailing = plan_trailing_stop(asset, side, reference, atr, 1.0 if side == "long" else 0.8)

        return PyramidPlan(
            asset=asset,
            side=side,
            eligible=add_size > 0,
            add_size=add_size,
            max_exposure=max_exposure,
            trailing_stop=trailing,
            reason_codes=(
                "parabolic_management",
                "pyramid_requires_profit_gt_1r",
                "pyramid_add_size_25pct_cap",
                "pyramid_max_exposure_150pct",
                "atr_trailing_stop_plan",
            ),
        )

    async def boot(self) -> None:
        """Move the planning engine to SYNC without touching live exchange state."""

        self.state = "SYNC"

    async def sync(self) -> None:
        """Run mocked reconciliation when supplied, then mark READY."""

        if self.reconciler is not None and hasattr(self.reconciler, "full_reconcile"):
            self.reconciler.full_reconcile()
        self.state = "READY"

    async def on_bar_close(self, bar: Any) -> None:
        """Runtime event loop is intentionally deferred until live execution work."""

        raise NotImplementedError("Live execution loop is not implemented in Phase 1B Step 8")

    async def manage_open_position(self, position: Any, snap: Any) -> None:
        """Live position management is intentionally deferred."""

        raise NotImplementedError("Live position management is not implemented in Phase 1B Step 8")

    async def place_long(self, signal: Any, snap: Any, regime: Any) -> None:
        """Refuse live long placement."""

        raise NotImplementedError("Live long placement is disabled in Phase 1B Step 8")

    async def place_short(self, signal: Any, snap: Any, regime: Any) -> None:
        """Refuse live short placement."""

        raise NotImplementedError("Live short placement is disabled in Phase 1B Step 8")

    async def run_forever(self) -> None:
        """Refuse the live top-level loop."""

        raise NotImplementedError("Live execution loop is disabled in Phase 1B Step 8")


def _reject_constitution_violations(
    side: str,
    proposed_stop: Decimal,
    risk_decision: Any,
    market_snapshot: Any,
    position_snapshot: Any,
) -> None:
    """V2: never widen SL; never martingale / revenge / streak / confidence sizing."""

    from ..v2.ladder import reject_sl_widen

    snapshot = _get(risk_decision, "snapshot", None) or {}
    flags = (
        "martingale",
        "add_to_loser",
        "revenge_sizing",
        "size_from_streak",
        "size_from_confidence",
        "fomo_chase",
    )
    for flag in flags:
        if bool(_get(snapshot, flag, False)) or bool(_get(risk_decision, flag, False)):
            code = "NO_TRADE_REVENGE_SIZE" if "revenge" in flag or "streak" in flag or "confidence" in flag else "NO_TRADE_MARTINGALE"
            if flag == "fomo_chase":
                code = "NO_TRADE_SLIPPAGE"
            raise ExecutionRejected(code)

    current = _first_present(
        market_snapshot,
        position_snapshot,
        snapshot if isinstance(snapshot, dict) else None,
        keys=("current_stop", "stop_price"),
        default=None,
    )
    if current is None:
        return
    try:
        current_stop = Decimal(str(current))
    except Exception:
        return
    reason = reject_sl_widen(side, current_stop, proposed_stop)
    if reason is not None:
        raise ExecutionRejected(reason.value)


def _x_signal_active(signal: Any) -> bool:
    extra = _get(signal, "extra", None) or {}
    if isinstance(extra, dict) and extra.get("x_signal_active"):
        return True
    raw = _get(signal, "snapshot_json", "")
    if not raw:
        return False
    try:
        payload = json.loads(str(raw)) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        return False
    return bool(isinstance(payload, dict) and payload.get("x_signal_active"))


def _planner_for(asset: str, orders: Any) -> Any:
    if orders is not None and all(
        hasattr(orders, name) for name in ("plan_market", "plan_reduce_only_stop", "plan_tp_ladder")
    ):
        return orders
    return OrderManager(asset=asset)


def _signal_tp_levels(signal: Any) -> tuple[tuple[float, float], ...] | None:
    raw = _get(signal, "proposed_tp_plan", None)
    if not raw:
        return None
    levels: list[tuple[float, float]] = []
    for item in raw:
        r_value = _get(item, "r", _get(item, "r_multiple", None))
        fraction = _get(item, "fraction", None)
        if r_value is not None and fraction is not None:
            levels.append((float(r_value), float(fraction)))
    return tuple(levels) if levels else None


def _risk_approved(risk: Any) -> bool:
    explicit = _first_present(risk, keys=("approved", "allowed"), default=None)
    if explicit is not None:
        return bool(explicit)
    try:
        return _risk_size(risk) > 0
    except Exception:
        return False


def _risk_size(risk: Any) -> Decimal:
    return _decimal(_first_present(risk, keys=("proposed_size", "approved_size", "size"), default=0))


def _risk_reason(risk: Any) -> str:
    return str(_first_present(risk, keys=("reason", "mode"), default="ok"))


def _reason_codes(signal: Any) -> tuple[str, ...]:
    raw = _get(signal, "reason_codes", ())
    return tuple(str(item) for item in raw)


def _snapshot_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, dict):
        return dict(value)
    if hasattr(value, "__dict__"):
        return {key: val for key, val in vars(value).items() if not key.startswith("_")}
    return {"repr": repr(value)}


def _first_present(*sources: Any, keys: tuple[str, ...], default: Any) -> Any:
    for source in sources:
        if source is None:
            continue
        for key in keys:
            marker = object()
            value = _get(source, key, marker)
            if value is not marker and value is not None:
                return value
    return default


def _get(source: Any, key: str, default: Any) -> Any:
    if source is None:
        return default
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _cfg(cfg: Any, key: str, default: Any, *, section: str | None = None) -> Any:
    if cfg is None:
        return default
    source = cfg.get(section, cfg) if isinstance(cfg, dict) and section else cfg
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _decimal(value: Any) -> Decimal:
    if value is None:
        raise ExecutionRejected("required decimal value is missing")
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    return int(value)
