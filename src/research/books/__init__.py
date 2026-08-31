"""Research strategy books. Paper/research only. Not live trading."""

from typing import Any

__all__ = [
    "HISTORICAL_NOTE",
    "STATUS",
    "XSignalResult",
    "check_alt_short",
    "check_btc_long",
    "check_hype_long",
    "check_rejected_generic",
    "evaluate_x_signal",
]


def __getattr__(name: str) -> Any:
    if name in {"HISTORICAL_NOTE", "STATUS", "check_rejected_generic"}:
        from . import rejected_generic

        return getattr(rejected_generic, name)
    if name in {"XSignalResult", "evaluate_x_signal"}:
        from . import x_signal

        return getattr(x_signal, name)
    if name == "check_alt_short":
        from . import alt_short

        return alt_short.check_alt_short
    if name == "check_btc_long":
        from . import btc_long

        return btc_long.check_btc_long
    if name == "check_hype_long":
        from . import hype_long

        return hype_long.check_hype_long
    raise AttributeError(name)
