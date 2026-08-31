"""Locked research/trading policy.

These modules gate decisions. Comments alone are not the policy.
"""

from .btc_regime import BtcRegime, classify_btc_regime
from .direction import PolicyDecision, allowed_sides, authorize, normalize_asset
from .invariants import V2Invariants, load_invariants
from .language import contains_forbidden_language, sanitize_text
from .permissions import BookId, PermissionDecision, authorize_book, permitted_books
from .quality import QualityDecision, market_quality_gate
from .rejection import RejectionReason

__all__ = [
    "BookId",
    "BtcRegime",
    "PermissionDecision",
    "PolicyDecision",
    "QualityDecision",
    "RejectionReason",
    "V2Invariants",
    "allowed_sides",
    "authorize",
    "authorize_book",
    "classify_btc_regime",
    "contains_forbidden_language",
    "load_invariants",
    "market_quality_gate",
    "normalize_asset",
    "permitted_books",
    "sanitize_text",
]
