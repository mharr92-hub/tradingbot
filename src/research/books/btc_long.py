"""Book A — BTC_LONG. Research/paper candidate. Not live trading."""

from __future__ import annotations

from typing import Any

from ...policy.permissions import BookId, authorize_book
from ...signals.filters import SignalDecision
from .stack import long_continuation_decision, resolve_btc_regime

BOOK = BookId.BTC_LONG


def check_btc_long(snap: Any, cfg: Any = None, *, enabled: bool = True) -> SignalDecision:
    """BTC long continuation gated by BTC's own 4h/1h regime UP."""

    btc_regime = resolve_btc_regime(snap)
    enabled_books = (BOOK.value,) if enabled else ()
    permission = authorize_book(
        BOOK,
        "BTC",
        "long",
        btc_regime,
        enabled_books=enabled_books,
    )
    if not permission.allowed:
        blocked = long_continuation_decision(
            snap, asset="BTC", book=BOOK.value, btc_regime=btc_regime, cfg=cfg
        )
        return SignalDecision(
            fire=False,
            asset="BTC",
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
            extra={"book": BOOK.value, "btc_regime": btc_regime.value},
        )
    return long_continuation_decision(snap, asset="BTC", book=BOOK.value, btc_regime=btc_regime, cfg=cfg)
