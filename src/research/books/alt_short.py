"""Book C — ALT_SHORT (X_SIGNAL). Research/paper candidate. Not live trading.

Universe: Hyperliquid cryptos except BTC, HYPE, ETH.
Direction: short only. Without the X_SIGNAL AND → no trade.
If per-alt OI/funding/depth is missing, return no trades and log missing fields.
"""

from __future__ import annotations

from typing import Any

from ...policy.direction import normalize_asset
from ...policy.permissions import BookId, authorize_book
from ...signals.filters import SignalDecision, TPLevel, snapshot_json
from .stack import resolve_btc_regime
from .x_signal import evaluate_x_signal

BOOK = BookId.ALT_SHORT
EXCLUDED = frozenset({"BTC", "HYPE", "ETH"})


def check_alt_short(snap: Any, cfg: Any = None, *, enabled: bool = True) -> SignalDecision:
    """Short-only alt entry. Fail closed on missing X_SIGNAL inputs."""

    asset = normalize_asset(_get(snap, "asset", "UNKNOWN"))
    btc_regime = resolve_btc_regime(snap)
    x_signal = evaluate_x_signal(snap, cfg)
    enabled_books = (BOOK.value,) if enabled else ()

    if asset in EXCLUDED:
        return _blocked(snap, asset, "alt_short_universe_excluded", x_signal, btc_regime, cfg)

    permission = authorize_book(
        BOOK,
        asset,
        "short",
        btc_regime,
        x_signal_kind=x_signal.kind,
        x_signal_active=x_signal.fire,
        enabled_books=enabled_books,
    )
    if not x_signal.fire:
        reason = "x_signal_missing_data" if x_signal.missing_data else "x_signal_and_failed"
        return _blocked(snap, asset, reason, x_signal, btc_regime, cfg)
    if not permission.allowed:
        return _blocked(snap, asset, permission.reason, x_signal, btc_regime, cfg)

    return SignalDecision(
        fire=True,
        asset=asset,
        side="short",
        timestamp=int(_get(snap, "timestamp", _get(snap, "ts_ms", 0)) or 0),
        regime=str(_get(snap, "regime", "BEAR")),
        confidence_score=min(100.0, 60.0),
        reason_codes=tuple(["book:ALT_SHORT", f"x_signal:{x_signal.kind}", *x_signal.reasons]),
        invalidation_reason=None,
        proposed_stop_atr_mult=float(_cfg(cfg, "short_sl_atr_mult", 0.9, section="stops")),
        proposed_tp_plan=_tp_plan(cfg),
        snapshot_json=snapshot_json(snap),
        rules_passed=("x_signal_and", "permission", "direction_short"),
        rules_failed=(),
        extra={
            "book": BOOK.value,
            "x_signal_active": True,
            "x_signal_kind": x_signal.kind,
            "btc_regime": btc_regime.value,
            "missing_data": list(x_signal.missing_data),
        },
    )


def _blocked(
    snap: Any,
    asset: str,
    reason: str,
    x_signal: Any,
    btc_regime: Any,
    cfg: Any,
) -> SignalDecision:
    missing = tuple(getattr(x_signal, "missing_data", ()) or ())
    return SignalDecision(
        fire=False,
        asset=asset,
        side=None,
        timestamp=int(_get(snap, "timestamp", _get(snap, "ts_ms", 0)) or 0),
        regime=str(_get(snap, "regime", "CHOP")),
        confidence_score=0.0,
        reason_codes=tuple(
            [
                "book:ALT_SHORT",
                f"blocked:{reason}",
                *tuple(f"missing:{item}" for item in missing),
                *tuple(getattr(x_signal, "reasons", ()) or ()),
            ]
        ),
        invalidation_reason=reason,
        proposed_stop_atr_mult=float(_cfg(cfg, "short_sl_atr_mult", 0.9, section="stops")),
        proposed_tp_plan=_tp_plan(cfg),
        snapshot_json=snapshot_json(snap),
        rules_passed=(),
        rules_failed=("x_signal",),
        extra={
            "book": BOOK.value,
            "x_signal_active": False,
            "x_signal_kind": getattr(x_signal, "kind", None),
            "btc_regime": getattr(btc_regime, "value", str(btc_regime)),
            "missing_data": list(missing),
        },
    )


def _tp_plan(cfg: Any) -> tuple[TPLevel, ...]:
    raw = _cfg(cfg, "short_tp", None, section="stops")
    default = ((0.6, 0.7), (1.2, 0.3))
    if raw is None:
        return tuple(TPLevel(r=r, fraction=frac) for r, frac in default)
    levels = []
    for item in raw:
        if isinstance(item, dict):
            levels.append(
                TPLevel(
                    r=float(item.get("R", item.get("r")) or 0),
                    fraction=float(item.get("frac", item.get("fraction")) or 0),
                )
            )
        else:
            levels.append(TPLevel(r=float(item[0]), fraction=float(item[1])))
    return tuple(levels)


def _get(source: Any, key: str, default: Any) -> Any:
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
