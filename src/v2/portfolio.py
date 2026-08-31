"""Simple correlation haircut. Not an optimizer. Does not raise existing caps."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ..policy.permissions import BookId


@dataclass(frozen=True)
class PortfolioView:
    """Risk units after correlation. Existing caps still apply on top."""

    long_units: float
    alt_short_units: float
    total_units: float
    notes: tuple[str, ...]


def correlated_units(
    open_books: Iterable[str],
    *,
    alt_short_count: int = 0,
    alt_haircut: float = 0.25,
) -> PortfolioView:
    """BTC+HYPE longs are one cluster. N alt shorts are not N independent bets."""

    books = {str(item).upper() for item in open_books}
    longs = {BookId.BTC_LONG.value, BookId.HYPE_LONG.value} & books
    if len(longs) == 0:
        long_units = 0.0
    elif len(longs) == 1:
        long_units = 1.0
    else:
        long_units = 1.5

    if alt_short_count <= 0 and BookId.ALT_SHORT.value not in books:
        alt_units = 0.0
    else:
        n = max(alt_short_count, 1 if BookId.ALT_SHORT.value in books else 0)
        alt_units = 1.0 + max(0, n - 1) * float(alt_haircut)

    notes = []
    if len(longs) == 2:
        notes.append("btc_hype_longs_correlated")
    if alt_short_count > 1:
        notes.append("alt_shorts_not_independent")
    return PortfolioView(
        long_units=long_units,
        alt_short_units=alt_units,
        total_units=long_units + alt_units,
        notes=tuple(notes),
    )
