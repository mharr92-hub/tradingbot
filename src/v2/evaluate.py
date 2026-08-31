"""V2 trade evaluation: every mandatory gate, then ladder/RR. Paper only."""

from __future__ import annotations

import json
from dataclasses import replace
from decimal import Decimal
from typing import Any

from ..policy.btc_regime import BtcRegime
from ..policy.direction import authorize, normalize_asset
from ..policy.invariants import cannot_relax_with_confidence, load_invariants, load_v2_config
from ..policy.language import sanitize_text
from ..policy.permissions import BookId, authorize_book
from ..policy.quality import market_quality_gate
from ..policy.rejection import RejectionReason
from ..research.books.x_signal import evaluate_x_signal
from ..signals.filters import SignalDecision, TPLevel, snapshot_json
from .confirmations import confirmation_1, confirmation_2, htf_alignment
from .ladder import (
    build_entries,
    entry_weights,
    estimate_cost_r,
    net_basket_r,
    reject_sl_widen,
    structural_stop,
    structural_tps,
    weighted_average_entry,
    worst_case_loss_ok,
)
from .liquidation import evaluate_liquidation, liquidation_alone_is_not_enough
from .machine import replay_events
from .models import (
    TradeCandidate,
    empty_liquidation,
    new_trade_id,
)
from .stacks import STACK_HTF_1H_EXEC_15M, STACK_V2_5M, five_m_is_mandatory, resolve_stack
from .util import get, optional_decimal, optional_float, optional_int

BOOK_FOR_ASSET = {
    "BTC": BookId.BTC_LONG,
    "HYPE": BookId.HYPE_LONG,
}


def evaluate_v2(
    snap: Any,
    *,
    cfg: Any = None,
    book: BookId | str | None = None,
    enabled: bool = True,
    v2_cfg: dict[str, Any] | None = None,
    stack: str | None = None,
    require_flip: bool | None = None,
) -> TradeCandidate:
    """Produce an auditable candidate. Missing any gate → explicit rejection_reason.

    ``require_flip=False`` is research ablation only (generic 1h+15m trend). Default books
    always require the liquidation flip. Live stays OFF.
    """

    invariants = load_invariants()
    cannot_relax_with_confidence(invariants, confidence=optional_float(get(snap, "confidence_score", None)))
    v2 = v2_cfg or load_v2_config()
    asset = normalize_asset(get(snap, "asset", get(snap, "symbol", "UNKNOWN")))
    intended_side = _intended_side(asset, book)
    resolved_book = _book(book, asset)
    btc_regime = _btc_regime(snap)
    resolved_stack = resolve_stack(snap, v2, explicit=stack)
    flip_required = True if require_flip is None else bool(require_flip)

    candidate = _blank(asset, intended_side, resolved_book, snap)
    candidate.extra.update({"stack": resolved_stack, "require_flip": flip_required})

    if bool(get(snap, "martingale", False)) or bool(get(snap, "add_to_loser", False)):
        return _reject(candidate, RejectionReason.NO_TRADE_MARTINGALE, snap, extra={"note": "no martingale"})
    if bool(get(snap, "revenge_sizing", False)) or bool(get(snap, "size_from_streak", False)):
        return _reject(candidate, RejectionReason.NO_TRADE_REVENGE_SIZE, snap)
    if bool(get(snap, "size_from_confidence", False)):
        return _reject(candidate, RejectionReason.NO_TRADE_REVENGE_SIZE, snap, extra={"note": "edge decides whether"})
    if bool(get(snap, "fomo_chase", False)):
        return _reject(candidate, RejectionReason.NO_TRADE_SLIPPAGE, snap)

    direction = authorize(asset, intended_side, x_signal_active=intended_side == "short")
    if not direction.allowed:
        return _reject(candidate, RejectionReason.NO_TRADE_WRONG_SYMBOL_CLASS, snap, extra={"policy": direction.reason})

    enabled_books = (resolved_book.value,) if enabled else ()
    x_kind = None
    x_active = intended_side == "short"
    if resolved_book is BookId.ALT_SHORT:
        xyz = _alt_xyz(snap, cfg, v2)
        if xyz is not None:
            return xyz
        x_signal = evaluate_x_signal(snap, cfg)
        x_kind = x_signal.kind
        x_active = x_signal.fire
        if not x_signal.fire:
            reason = (
                RejectionReason.NO_TRADE_DATA_STALE
                if x_signal.missing_data
                else RejectionReason.NO_TRADE_REGIME
            )
            return _reject(
                candidate,
                reason,
                snap,
                missing=x_signal.missing_data,
                extra={"x_signal": list(x_signal.reasons)},
            )

    permission = authorize_book(
        resolved_book,
        asset,
        intended_side,
        btc_regime,
        x_signal_kind=x_kind,
        x_signal_active=x_active,
        enabled_books=enabled_books,
    )
    if not permission.allowed:
        reason = (
            RejectionReason.NO_TRADE_BOOK_DISABLED
            if permission.reason in {"book_not_enabled", "rejected_generic_not_research_path"}
            else RejectionReason.NO_TRADE_REGIME
        )
        if "asset" in permission.reason or "universe" in permission.reason:
            reason = RejectionReason.NO_TRADE_WRONG_SYMBOL_CLASS
        return _reject(candidate, reason, snap, extra={"permission": permission.reason})

    quality = market_quality_gate(snap, cfg, side=intended_side)
    if not quality.allowed:
        if quality.reason == "MARKET_QUALITY_MISSING":
            return _reject(
                candidate,
                RejectionReason.NO_TRADE_DATA_STALE,
                snap,
                missing=quality.missing_fields,
            )
        if "spread" in ",".join(quality.unsafe_fields) or "slippage" in ",".join(quality.unsafe_fields):
            code = (
                RejectionReason.NO_TRADE_SLIPPAGE
                if "slippage" in ",".join(quality.unsafe_fields)
                else RejectionReason.NO_TRADE_INSUFFICIENT_LIQUIDITY
            )
            return _reject(candidate, code, snap, extra={"unsafe": list(quality.unsafe_fields)})
        return _reject(candidate, RejectionReason.NO_TRADE_INSUFFICIENT_LIQUIDITY, snap)

    if _data_stale(snap, v2):
        return _reject(candidate, RejectionReason.NO_TRADE_DATA_STALE, snap, missing=_stale_fields(snap))

    htf_ok, htf_reason, htf_meta = htf_alignment(snap, intended_side, stack=resolved_stack)
    candidate.regime_4h = str(htf_meta.get("regime_4h"))
    candidate.trend_1h = str(htf_meta.get("trend_1h"))
    if not htf_ok and htf_reason is not None:
        return _reject(candidate, htf_reason, snap, extra={"htf": htf_meta, "stack": resolved_stack})

    liq = evaluate_liquidation(snap, side=intended_side, cfg=v2)
    candidate.liquidation = liq
    if liq.missing == ("liquidation",) or "liq_notional" in liq.missing or "liq_rolling_history" in liq.missing:
        return _reject(candidate, RejectionReason.NO_TRADE_DATA_STALE, snap, missing=liq.missing)
    if "liq_stale" in liq.missing:
        return _reject(candidate, RejectionReason.NO_TRADE_DATA_STALE, snap, missing=("liq_stale",))
    if "liq_missing_treated_as_zero" in liq.missing:
        return _reject(candidate, RejectionReason.NO_TRADE_DATA_STALE, snap, missing=("missing_liq_not_zero",))
    if flip_required and (liquidation_alone_is_not_enough(liq) or not liq.flip):
        return _reject(candidate, RejectionReason.NO_TRADE_NO_LIQUIDATION_FLIP, snap)

    c1_ok, c1_type = confirmation_1(snap, intended_side, cfg)
    candidate.c1_type = c1_type
    candidate.c1_pass = c1_ok
    if not c1_ok:
        return _reject(candidate, RejectionReason.NO_TRADE_CONFIRMATION_1, snap)

    if five_m_is_mandatory(resolved_stack):
        c2_ok, c2_type = confirmation_2(snap, intended_side, cfg)
        candidate.c2_type = c2_type
        candidate.c2_pass = c2_ok
        if not c2_ok:
            return _reject(candidate, RejectionReason.NO_TRADE_CONFIRMATION_2, snap)
    else:
        # C1+C2 collapse onto 15m. 5m is optional fill/chase and must not block.
        candidate.c2_type = "15m_execution_collapsed"
        candidate.c2_pass = c1_ok

    expiration = {
        str(key): int(value)
        for key, value in (v2.get("setup_expiration_ms") or {}).items()
    } or {"liquidation": 14_400_000, "confirmation": 7_200_000, "trigger": 1_800_000, "pending_entry": 900_000}
    events = _event_timeline(snap, intended_side, stack=resolved_stack)
    if events is None:
        return _reject(candidate, RejectionReason.NO_TRADE_OUT_OF_ORDER, snap, extra={"events": "missing_timestamps"})
    machine = replay_events(
        intended_side, events, expiration_ms=expiration, now_ms=_now(snap), stack=resolved_stack
    )
    candidate.state = machine.state
    if machine.rejection is not None:
        return _reject(candidate, machine.rejection, snap, extra={"state": machine.state})
    if not machine.ready_for_risk:
        return _reject(candidate, RejectionReason.NO_TRADE_OUT_OF_ORDER, snap, extra={"state": machine.state})

    stop = structural_stop(snap, intended_side)
    widen = reject_sl_widen(intended_side, optional_decimal(get(snap, "current_stop", None)), stop)
    if stop is None or widen is not None:
        return _reject(candidate, widen or RejectionReason.NO_TRADE_INVALID_STOP, snap)
    candidate.stop_loss = stop

    weights = entry_weights(v2)
    entries = build_entries(snap, intended_side, stop=stop, weights=weights)
    if isinstance(entries, RejectionReason):
        return _reject(candidate, entries, snap)
    candidate.entries = entries
    candidate.entry_weights = weights
    wae = weighted_average_entry(entries)
    candidate.weighted_average_entry = wae
    if wae is None:
        return _reject(candidate, RejectionReason.NO_TRADE_INVALID_STOP, snap)

    tps = structural_tps(snap, intended_side, entry=wae, stop=stop, cfg=v2)
    if isinstance(tps, RejectionReason):
        return _reject(candidate, tps, snap)
    candidate.tps = tps
    candidate.tp_weights = tuple(rung.weight for rung in tps)

    risk = (wae - stop) if intended_side == "long" else (stop - wae)
    cost_r = estimate_cost_r(snap, risk_per_unit=risk, entry=wae)
    min_net = float(invariants.min_net_basket_rr_after_costs)
    gross, net, rr_reason = net_basket_r(
        entries=entries, tps=tps, stop=stop, side=intended_side, cost_r=cost_r, min_net=min_net
    )
    candidate.gross_basket_r = gross
    candidate.net_basket_r = net
    candidate.cost_r = cost_r
    if rr_reason is not None:
        return _reject(candidate, rr_reason, snap)

    if cost_r >= 1.0 or not worst_case_loss_ok(
        weights=weights,
        max_trade_risk=Decimal("1"),
        cost_quote=Decimal(str(cost_r)),
    ):
        return _reject(candidate, RejectionReason.NO_TRADE_LOW_RR, snap, extra={"worst_case": "costs_exceed_cap"})

    candidate.eligible = True
    candidate.rejection_reason = RejectionReason.ELIGIBLE
    candidate.data_quality = "pass"
    candidate.process_quality = "rule_perfect_candidate"
    candidate.state = "PLACE_ENTRY_LADDER"
    candidate.extra.update(
        {
            "book": resolved_book.value,
            "btc_regime": btc_regime.value,
            "x_signal_active": intended_side == "short",
            "paper_only": True,
            "live_execution": False,
            "stack": resolved_stack,
            "require_flip": flip_required,
            "framing": "candidate/edge/EV",
            "language": sanitize_text("candidate edge EV"),
        }
    )
    return candidate


def candidate_to_signal(candidate: TradeCandidate, snap: Any, cfg: Any = None) -> SignalDecision:
    """Bridge V2 candidates onto the existing SignalDecision / Engine path."""

    fire = candidate.eligible and candidate.side in {"long", "short"}
    tp_plan = tuple(
        TPLevel(r=float(rung.r_multiple or 0), fraction=rung.weight) for rung in candidate.tps
    )
    extra = dict(candidate.extra)
    extra.update(
        {
            "trade_id": candidate.trade_id,
            "x_signal_active": candidate.side == "short" and fire,
            "v2": True,
            "rejection_reason": candidate.rejection_reason.value,
            "net_basket_r": candidate.net_basket_r,
            "missing_data": list(candidate.missing_data),
        }
    )
    return SignalDecision(
        fire=fire,
        asset=candidate.symbol,
        side=candidate.side if fire else None,
        timestamp=optional_int(get(snap, "timestamp", get(snap, "ts_ms", 0))) or 0,
        regime=str(get(snap, "regime", candidate.regime_4h or "CHOP")),
        confidence_score=0.0,
        reason_codes=(
            f"book:{candidate.strategy}",
            f"v2:{candidate.rejection_reason.value}",
            f"state:{candidate.state}",
        ),
        invalidation_reason=None if fire else candidate.rejection_reason.value,
        proposed_stop_atr_mult=float(get(snap, "proposed_stop_atr_mult", 1.1 if candidate.side == "long" else 0.9) or 1.1),
        proposed_tp_plan=tp_plan,
        snapshot_json=json.dumps(snap, default=str) if isinstance(snap, dict) else snapshot_json(snap),
        rules_passed=("v2_all_gates",) if fire else (),
        rules_failed=() if fire else (candidate.rejection_reason.value,),
        extra=extra,
    )


def evaluate_book(
    book: BookId | str,
    snap: Any,
    cfg: Any = None,
    *,
    enabled: bool = True,
    stack: str | None = None,
    require_flip: bool | None = None,
) -> SignalDecision:
    """Book entrypoint used by BTC_LONG / HYPE_LONG / ALT_SHORT."""

    candidate = evaluate_v2(
        snap, cfg=cfg, book=book, enabled=enabled, stack=stack, require_flip=require_flip
    )
    return candidate_to_signal(candidate, snap, cfg)


def _alt_xyz(snap: Any, cfg: Any, v2: dict[str, Any]) -> TradeCandidate | None:
    """Illiquid names and excluded assets are out before the AND stack."""

    asset = normalize_asset(get(snap, "asset", "UNKNOWN"))
    exclude = {str(item).upper() for item in v2.get("alt_short_xyz", {}).get("exclude", ["BTC", "HYPE", "ETH"])}
    candidate = _blank(asset, "short", BookId.ALT_SHORT, snap)
    if asset in exclude:
        return _reject(candidate, RejectionReason.NO_TRADE_WRONG_SYMBOL_CLASS, snap)
    xyz = v2.get("alt_short_xyz", {})
    volume = optional_decimal(get(snap, "volume_usd", get(snap, "notional_volume", None)))
    oi = optional_decimal(get(snap, "oi", get(snap, "oi_usd", None)))
    depth = optional_decimal(get(snap, "top5_depth", get(snap, "depth_usd", None)))
    missing: list[str] = []
    if volume is None:
        missing.append("volume_usd")
    elif volume < Decimal(str(xyz.get("min_volume_usd", 0))):
        return _reject(candidate, RejectionReason.NO_TRADE_INSUFFICIENT_LIQUIDITY, snap)
    if oi is None:
        missing.append("oi")
    elif oi < Decimal(str(xyz.get("min_oi_usd", 0))):
        return _reject(candidate, RejectionReason.NO_TRADE_INSUFFICIENT_LIQUIDITY, snap)
    if depth is None:
        missing.append("depth")
    elif depth < Decimal(str(xyz.get("min_depth_usd", 0))):
        return _reject(candidate, RejectionReason.NO_TRADE_INSUFFICIENT_LIQUIDITY, snap)
    if missing:
        return _reject(candidate, RejectionReason.NO_TRADE_DATA_STALE, snap, missing=tuple(missing))
    if bool(xyz.get("require_relative_weakness_vs_btc", True)):
        rs = optional_float(get(snap, "rs_percentile_vs_btc", get(snap, "rs_percentile", None)))
        if rs is None and get(snap, "btc_regime", None) != "BTC_DOWN" and get(snap, "btc_trend_4h_up", None) is not False:
            return _reject(candidate, RejectionReason.NO_TRADE_DATA_STALE, snap, missing=("rs_percentile_vs_btc",))
    mode = str(xyz.get("explosive_btc_bull_mode", "report"))
    if bool(get(snap, "explosive_btc_bull", False)) and mode == "disable":
        return _reject(candidate, RejectionReason.NO_TRADE_REGIME, snap, extra={"explosive_btc_bull": "tested_disable"})
    return None


def _blank(asset: str, side: str | None, book: BookId, snap: Any) -> TradeCandidate:
    return TradeCandidate(
        trade_id=new_trade_id(),
        symbol=asset,
        side=side,
        strategy=book.value,
        regime_4h=None,
        trend_1h=None,
        c1_type=None,
        c1_pass=False,
        c2_type=None,
        c2_pass=False,
        liquidation=empty_liquidation(),
        entries=(),
        stop_loss=None,
        tps=(),
        entry_weights=(),
        tp_weights=(),
        weighted_average_entry=None,
        gross_basket_r=None,
        net_basket_r=None,
        cost_r=None,
        data_quality="unknown",
        eligible=False,
        rejection_reason=RejectionReason.NO_TRADE_REGIME,
        missing_data=(),
        state="WAIT",
        process_quality="blocked",
        extra={"asset": asset, "timestamp": get(snap, "timestamp", None)},
    )


def _reject(
    candidate: TradeCandidate,
    reason: RejectionReason,
    snap: Any,
    *,
    missing: tuple[str, ...] = (),
    extra: dict[str, Any] | None = None,
) -> TradeCandidate:
    payload = extra or {}
    payload["framing"] = "candidate/edge/EV"
    return replace(
        candidate,
        eligible=False,
        rejection_reason=reason,
        missing_data=tuple(missing),
        data_quality="fail" if reason == RejectionReason.NO_TRADE_DATA_STALE else candidate.data_quality,
        process_quality="rule_perfect_no_trade",
        extra={**candidate.extra, **payload},
        side=None,
    )


def _intended_side(asset: str, book: BookId | str | None) -> str:
    if book is not None:
        resolved = book if isinstance(book, BookId) else BookId(str(book).upper())
        if resolved is BookId.ALT_SHORT:
            return "short"
        return "long"
    if asset in {"BTC", "HYPE"}:
        return "long"
    return "short"


def _book(book: BookId | str | None, asset: str) -> BookId:
    if book is None:
        return BOOK_FOR_ASSET.get(asset, BookId.ALT_SHORT)
    return book if isinstance(book, BookId) else BookId(str(book).upper())


def _btc_regime(snap: Any) -> BtcRegime:
    explicit = get(snap, "btc_regime", None)
    if explicit is not None:
        try:
            return BtcRegime(str(explicit))
        except ValueError:
            text = str(explicit).upper()
            if text in {"UP", "BTC_UP"}:
                return BtcRegime.UP
            if text in {"DOWN", "BTC_DOWN"}:
                return BtcRegime.DOWN
            if text in {"CHOP", "BTC_CHOP"}:
                return BtcRegime.CHOP
    from ..policy.btc_regime import classify_btc_regime

    return classify_btc_regime(
        get(snap, "btc_trend_4h_up", get(snap, "btc_4h_up", None)),
        get(snap, "btc_trend_1h_up", get(snap, "btc_1h_up", None)),
    )


def _now(snap: Any) -> int | None:
    return optional_int(get(snap, "timestamp", get(snap, "ts_ms", None)))


def _data_stale(snap: Any, v2: dict[str, Any]) -> bool:
    if bool(get(snap, "data_stale", False)):
        return True
    if get(snap, "liq_missing_as_zero", False):
        return True
    candles_age = optional_int(get(snap, "candles_age_ms", 0))
    stale_ms = int((v2.get("setup_expiration_ms") or {}).get("trigger", 1_800_000))
    return candles_age is not None and candles_age > stale_ms


def _stale_fields(snap: Any) -> tuple[str, ...]:
    fields: list[str] = []
    if bool(get(snap, "data_stale", False)):
        fields.append("data_stale")
    if get(snap, "liq_missing_as_zero", False):
        fields.append("missing_liq_not_zero")
    return tuple(fields)


def _event_timeline(snap: Any, side: str, *, stack: str = STACK_HTF_1H_EXEC_15M) -> list[tuple[str, int]] | None:
    """Build strictly-increasing event timestamps. Missing timestamps fail closed.

    Default stack does not require a 5m ``c2_ts``. Sibling ``v2_5m`` still does.
    """

    ts = _now(snap) or 0
    def _ts(key: str, fallback_offset: int) -> int | None:
        value = optional_int(get(snap, key, None))
        if value is not None:
            return value
        if bool(get(snap, "synthetic_sequence", False)):
            return ts + fallback_offset
        return None

    need_5m = stack == STACK_V2_5M
    if side == "long":
        spec = [
            ("htf", "htf_ts", 0),
            ("long_liquidation", "liq_ts", 1),
            ("absorption_reclaim", "reclaim_ts", 2),
            ("confirmation_15m", "c1_ts", 3),
        ]
        if need_5m:
            spec.append(("confirmation_5m", "c2_ts", 4))
        spec.append(("validate_rr", "rr_ts", 5 if need_5m else 4))
    else:
        spec = [
            ("htf", "htf_ts", 0),
            ("short_squeeze", "squeeze_ts", 1),
            ("short_liquidation", "liq_ts", 2),
            ("exhaustion_rejection", "reject_ts", 3),
            ("confirmation_15m", "c1_ts", 4),
        ]
        if need_5m:
            spec.append(("confirmation_5m", "c2_ts", 5))
        spec.append(("validate_rr", "rr_ts", 6 if need_5m else 5))
    events: list[tuple[str, int]] = []
    for kind, key, offset in spec:
        stamp = _ts(key, offset)
        if stamp is None:
            return None
        events.append((kind, stamp))
    return events
