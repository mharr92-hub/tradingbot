"""Research strategy books. Paper/research only. Not live trading."""

from .alt_short import check_alt_short
from .btc_long import check_btc_long
from .hype_long import check_hype_long
from .rejected_generic import HISTORICAL_NOTE, STATUS, check_rejected_generic
from .x_signal import XSignalResult, evaluate_x_signal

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
