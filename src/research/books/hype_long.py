"""Book B — HYPE_LONG. Research/paper candidate. Not live trading.

Hard-gated by REAL BTC 4h/1h regime, not HYPE's own 4h reused as BTC.
Liquidation magnitude alone is never an entry; V2 requires a chronological liquidation FLIP.
Buyback is not an entry trigger (optional sizing stub if present).
"""

from __future__ import annotations

from typing import Any

from ...policy.permissions import BookId, authorize_book
from ...signals.filters import SignalDecision
from ...v2.evaluate import evaluate_book
from .stack import long_continuation_decision, resolve_btc_regime

BOOK = BookId.HYPE_LONG


def check_hype_long(snap: Any, cfg: Any = None, *, enabled: bool = True) -> SignalDecision:
    """HYPE long continuation, flat unless real BTC regime is UP. Never short."""

    btc_regime = resolve_btc_regime(snap)
    enabled_books = (BOOK.value,) if enabled else ()
    permission = authorize_book(
        BOOK,
        "HYPE",
        "long",
        btc_regime,
        enabled_books=enabled_books,
    )
    if not permission.allowed:
        blocked = long_continuation_decision(
            snap, asset="HYPE", book=BOOK.value, btc_regime=btc_regime, cfg=cfg
        )
        return SignalDecision(
            fire=False,
            asset="HYPE",
            side=None,
            timestamp=blocked.timestamp,
            regime=blocked.regime,
            confidence_score=0.0,
            reason_codes=tuple([f"book:{BOOK.value}", f"blocked:{permission.reason}"]),
            invalidation_reason=permission.reason,
            proposed_stop_atr_mult=blocked.proposed_stop_atr_mult,
            proposed_tp_plan=blocked.proposed_tp_plan,
            snapshot_json=blocked.snapshot_json,
            rules_passed=(),
            rules_failed=("permission",),
            extra={"book": BOOK.value, "btc_regime": btc_regime.value, "liquidation_entries": False},
        )
    return evaluate_book(BOOK, snap, cfg, enabled=enabled)
