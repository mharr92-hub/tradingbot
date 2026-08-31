"""Portfolio permission matrix for the three research books.

This is a permission table, not an optimizer. Books are OFF unless explicitly
enabled. Regime still has to permit the book.

BTC_UP:  BTC_LONG + HYPE_LONG; ALT_SHORT only idiosyncratic X_SIGNAL
BTC_CHOP: flat all books
BTC_DOWN: BTC_LONG and HYPE_LONG flat; ALT_SHORT only systemic X_SIGNAL
UNKNOWN:  flat all books (fail closed)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Literal

from .btc_regime import BtcRegime, classify_btc_regime
from .direction import authorize, normalize_asset

XSignalKind = Literal["systemic", "idiosyncratic"]


class BookId(str, Enum):
    """Research books. REJECTED_GENERIC is isolated and never auto-enabled."""

    BTC_LONG = "BTC_LONG"
    HYPE_LONG = "HYPE_LONG"
    ALT_SHORT = "ALT_SHORT"
    REJECTED_GENERIC = "REJECTED_GENERIC"


BOOK_ASSETS: dict[BookId, str] = {
    BookId.BTC_LONG: "BTC",
    BookId.HYPE_LONG: "HYPE",
    BookId.ALT_SHORT: "ALT",
}

BOOK_SIDES: dict[BookId, str] = {
    BookId.BTC_LONG: "long",
    BookId.HYPE_LONG: "long",
    BookId.ALT_SHORT: "short",
}


@dataclass(frozen=True)
class PermissionDecision:
    """Whether a book may open a new position right now."""

    allowed: bool
    book: BookId
    btc_regime: BtcRegime
    reason: str
    enabled: bool


def permitted_books(
    btc_regime: BtcRegime | str,
    *,
    enabled_books: frozenset[str] | tuple[str, ...] | list[str] | None = None,
) -> frozenset[BookId]:
    """Books allowed by the matrix AND present in the enabled set.

    Default enabled set is empty: do not run all three books ON.
    """

    regime = _regime(btc_regime)
    enabled = _enabled(enabled_books)
    matrix = _matrix(regime)
    return frozenset(book for book in matrix if book.value in enabled)


def authorize_book(
    book: BookId | str,
    asset: Any,
    side: Any,
    btc_regime: BtcRegime | str,
    *,
    x_signal_kind: XSignalKind | None = None,
    x_signal_active: bool = False,
    enabled_books: frozenset[str] | tuple[str, ...] | list[str] | None = None,
) -> PermissionDecision:
    """Gate a specific book trade. Direction policy is applied first."""

    resolved = _book(book)
    regime = _regime(btc_regime)
    enabled = _enabled(enabled_books)
    is_enabled = resolved.value in enabled and resolved is not BookId.REJECTED_GENERIC

    if resolved is BookId.REJECTED_GENERIC:
        return PermissionDecision(
            allowed=False,
            book=resolved,
            btc_regime=regime,
            reason="rejected_generic_not_research_path",
            enabled=False,
        )
    if not is_enabled:
        return PermissionDecision(
            allowed=False,
            book=resolved,
            btc_regime=regime,
            reason="book_not_enabled",
            enabled=False,
        )

    direction = authorize(asset, side, x_signal_active=x_signal_active or resolved is BookId.ALT_SHORT)
    if not direction.allowed:
        return PermissionDecision(
            allowed=False,
            book=resolved,
            btc_regime=regime,
            reason=direction.reason,
            enabled=True,
        )

    asset_key = normalize_asset(asset)
    if resolved is BookId.BTC_LONG and asset_key != "BTC":
        return PermissionDecision(False, resolved, regime, "btc_long_asset_mismatch", True)
    if resolved is BookId.HYPE_LONG and asset_key != "HYPE":
        return PermissionDecision(False, resolved, regime, "hype_long_asset_mismatch", True)
    if resolved is BookId.ALT_SHORT and asset_key in {"BTC", "HYPE", "ETH"}:
        return PermissionDecision(False, resolved, regime, "alt_short_universe_excluded", True)

    expected_side = BOOK_SIDES[resolved]
    if str(side).lower() != expected_side:
        return PermissionDecision(False, resolved, regime, "book_side_mismatch", True)

    if regime in {BtcRegime.CHOP, BtcRegime.UNKNOWN}:
        return PermissionDecision(False, resolved, regime, "btc_regime_flat_all_books", True)

    if resolved in {BookId.BTC_LONG, BookId.HYPE_LONG}:
        if regime is not BtcRegime.UP:
            return PermissionDecision(False, resolved, regime, "long_books_require_btc_up", True)
        return PermissionDecision(True, resolved, regime, "ok", True)

    # ALT_SHORT
    if not x_signal_active:
        return PermissionDecision(False, resolved, regime, "x_signal_off_no_alt_trade", True)
    if regime is BtcRegime.UP and x_signal_kind != "idiosyncratic":
        return PermissionDecision(False, resolved, regime, "btc_up_alt_short_requires_idiosyncratic", True)
    if regime is BtcRegime.DOWN and x_signal_kind != "systemic":
        return PermissionDecision(False, resolved, regime, "btc_down_alt_short_requires_systemic", True)
    return PermissionDecision(True, resolved, regime, "ok", True)


def _matrix(regime: BtcRegime) -> frozenset[BookId]:
    if regime is BtcRegime.UP:
        return frozenset({BookId.BTC_LONG, BookId.HYPE_LONG, BookId.ALT_SHORT})
    if regime is BtcRegime.DOWN:
        return frozenset({BookId.ALT_SHORT})
    return frozenset()


def _enabled(enabled_books: frozenset[str] | tuple[str, ...] | list[str] | None) -> frozenset[str]:
    if not enabled_books:
        return frozenset()
    return frozenset(str(item).upper() for item in enabled_books)


def _book(book: BookId | str) -> BookId:
    if isinstance(book, BookId):
        return book
    return BookId(str(book).upper())


def _regime(value: BtcRegime | str) -> BtcRegime:
    if isinstance(value, BtcRegime):
        return value
    text = str(value).upper()
    try:
        return BtcRegime(text if text.startswith("BTC_") else f"BTC_{text}")
    except ValueError:
        if text in {"UP", "BULL", "STRONG_BULL"}:
            return BtcRegime.UP
        if text in {"DOWN", "BEAR", "RISK_OFF"}:
            return BtcRegime.DOWN
        if text in {"CHOP", "PARABOLIC"}:
            return BtcRegime.CHOP
        return classify_btc_regime(None, None)
