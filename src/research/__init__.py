"""Offline research helpers.

Research modules in this package are observation-only. They must not place
orders or enable live execution. The three strategy books live in ``books``.
"""

from typing import Any

__all__ = [
    "HISTORICAL_NOTE",
    "STATUS",
    "check_alt_short",
    "check_btc_long",
    "check_hype_long",
    "check_rejected_generic",
    "evaluate_x_signal",
]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from . import books

        return getattr(books, name)
    raise AttributeError(name)
