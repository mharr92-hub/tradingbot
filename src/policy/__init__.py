"""Locked research/trading policy.

These modules gate decisions. Comments alone are not the policy.
"""

from .btc_regime import BtcRegime, classify_btc_regime
from .direction import PolicyDecision, allowed_sides, authorize, normalize_asset
from .permissions import BookId, PermissionDecision, authorize_book, permitted_books
from .quality import QualityDecision, market_quality_gate

__all__ = [
    "BookId",
    "BtcRegime",
    "PermissionDecision",
    "PolicyDecision",
    "QualityDecision",
    "allowed_sides",
    "authorize",
    "authorize_book",
    "classify_btc_regime",
    "market_quality_gate",
    "normalize_asset",
    "permitted_books",
]
