"""Direction policy, BTC regime hard-gate, permission matrix, quality fail-closed."""

from __future__ import annotations

from src.policy.btc_regime import BtcRegime, classify_btc_regime
from src.policy.direction import allowed_sides, authorize
from src.policy.permissions import BookId, authorize_book, permitted_books
from src.policy.quality import market_quality_gate


def test_btc_and_hype_are_long_only() -> None:
    assert allowed_sides("BTC") == frozenset({"long"})
    assert allowed_sides("HYPE-PERP") == frozenset({"long"})
    assert authorize("BTC", "short").reason == "btc_short_forbidden"
    assert authorize("HYPE", "short").reason == "hype_short_forbidden"
    assert authorize("BTC", "long").allowed
    assert authorize("HYPE", "long").allowed


def test_eth_is_always_rejected() -> None:
    assert not authorize("ETH", "long").allowed
    assert not authorize("ETH", "short", x_signal_active=True).allowed
    assert authorize("ETH", "long").reason == "eth_no_trade"


def test_alt_long_rejected_and_x_signal_off_is_flat() -> None:
    assert authorize("SOL", "long").reason == "alt_long_forbidden"
    assert authorize("SOL", "short").reason == "x_signal_off_no_alt_trade"
    assert not authorize("SOL", "short", x_signal_active=False).allowed
    assert authorize("SOL", "short", x_signal_active=True).allowed


def test_btc_regime_hard_gate_uses_real_4h_1h_flags() -> None:
    assert classify_btc_regime(True, True) is BtcRegime.UP
    assert classify_btc_regime(False, True) is BtcRegime.DOWN
    assert classify_btc_regime(True, False) is BtcRegime.CHOP
    assert classify_btc_regime(None, None) is BtcRegime.UNKNOWN


def test_permission_matrix_books_off_by_default() -> None:
    assert permitted_books(BtcRegime.UP) == frozenset()
    assert not authorize_book(BookId.BTC_LONG, "BTC", "long", BtcRegime.UP).allowed
    enabled = ("BTC_LONG", "HYPE_LONG", "ALT_SHORT")
    assert BookId.BTC_LONG in permitted_books(BtcRegime.UP, enabled_books=enabled)
    assert BookId.HYPE_LONG in permitted_books(BtcRegime.UP, enabled_books=enabled)
    assert permitted_books(BtcRegime.CHOP, enabled_books=enabled) == frozenset()
    assert permitted_books(BtcRegime.DOWN, enabled_books=enabled) == frozenset({BookId.ALT_SHORT})


def test_alt_short_kind_matches_regime() -> None:
    enabled = ("ALT_SHORT",)
    up_idio = authorize_book(
        BookId.ALT_SHORT,
        "SOL",
        "short",
        BtcRegime.UP,
        x_signal_kind="idiosyncratic",
        x_signal_active=True,
        enabled_books=enabled,
    )
    up_sys = authorize_book(
        BookId.ALT_SHORT,
        "SOL",
        "short",
        BtcRegime.UP,
        x_signal_kind="systemic",
        x_signal_active=True,
        enabled_books=enabled,
    )
    down_sys = authorize_book(
        BookId.ALT_SHORT,
        "SOL",
        "short",
        BtcRegime.DOWN,
        x_signal_kind="systemic",
        x_signal_active=True,
        enabled_books=enabled,
    )
    assert up_idio.allowed
    assert not up_sys.allowed
    assert down_sys.allowed


def test_market_quality_fail_closed_on_missing() -> None:
    missing = market_quality_gate({"price": 1}, side="long")
    assert not missing.allowed
    assert missing.reason == "MARKET_QUALITY_MISSING"
    assert "spread_bps" in missing.missing_fields
    ok = market_quality_gate(
        {"spread_bps": 2, "slippage_est_bps": 5, "funding": 0.0001},
        {"filters": {"spread_bps_max": 7, "funding_long_max": 0.0007}, "execution": {"max_slippage_bps": 20}},
        side="long",
    )
    assert ok.allowed


def test_rejected_generic_never_enabled() -> None:
    decision = authorize_book(
        BookId.REJECTED_GENERIC, "HYPE", "long", BtcRegime.UP, enabled_books=("REJECTED_GENERIC",)
    )
    assert not decision.allowed
    assert decision.reason == "rejected_generic_not_research_path"
