"""V2 constitution gates. Paper only. Live stays off."""

from __future__ import annotations

from decimal import Decimal

import pytest

from src.execution.engine import Engine, ExecutionRejected, RiskDecision
from src.policy.invariants import load_invariants, load_v2_config
from src.policy.language import contains_forbidden_language, sanitize_text
from src.policy.rejection import RejectionReason
from src.research.books.alt_short import check_alt_short
from src.research.books.btc_long import check_btc_long
from src.research.books.hype_long import check_hype_long
from src.v2.evaluate import evaluate_v2
from src.v2.ladder import entry_weights, reject_sl_widen, stop_would_widen
from src.v2.liquidation import evaluate_liquidation, liquidation_alone_is_not_enough
from src.v2.research import ablation_table, classify_recommendation
from tests.unit.test_execution import risk, signal
from tests.unit.v2_fixtures import START, missing_5m, v2_long_snap, v2_short_snap


def test_btc_long_ok() -> None:
    candidate = evaluate_v2(v2_long_snap("BTC"), book="BTC_LONG", enabled=True)
    assert candidate.eligible
    assert candidate.side == "long"
    assert candidate.rejection_reason is RejectionReason.ELIGIBLE
    decision = check_btc_long(v2_long_snap("BTC"), enabled=True)
    assert decision.fire
    assert decision.side == "long"


def test_hype_long_ok() -> None:
    decision = check_hype_long(v2_long_snap("HYPE"), enabled=True)
    assert decision.fire
    assert decision.side == "long"


def test_eth_long_and_short_rejected() -> None:
    long_c = evaluate_v2(v2_long_snap("ETH"), book="BTC_LONG", enabled=True)
    short_c = evaluate_v2(v2_short_snap("ETH"), book="ALT_SHORT", enabled=True)
    assert not long_c.eligible
    assert not short_c.eligible
    assert long_c.rejection_reason is RejectionReason.NO_TRADE_WRONG_SYMBOL_CLASS
    eth = check_alt_short(v2_short_snap("ETH"), enabled=True)
    assert not eth.fire


def test_btc_short_and_hype_short_rejected() -> None:
    decision = check_btc_long(v2_long_snap("BTC"), enabled=True)
    assert decision.side != "short"
    btc_short = evaluate_v2({**v2_short_snap("BTC"), "asset": "BTC"}, book="ALT_SHORT", enabled=True)
    hype_short = evaluate_v2({**v2_short_snap("HYPE"), "asset": "HYPE"}, book="ALT_SHORT", enabled=True)
    assert btc_short.rejection_reason is RejectionReason.NO_TRADE_WRONG_SYMBOL_CLASS
    assert hype_short.rejection_reason is RejectionReason.NO_TRADE_WRONG_SYMBOL_CLASS


def test_alt_short_ok_and_alt_long_rejected() -> None:
    decision = check_alt_short(v2_short_snap("SOL"), enabled=True)
    assert decision.fire
    assert decision.side == "short"
    long_alt = evaluate_v2(v2_long_snap("SOL"), book="BTC_LONG", enabled=True)
    assert not long_alt.eligible
    assert long_alt.rejection_reason is RejectionReason.NO_TRADE_WRONG_SYMBOL_CLASS


def test_no_htf_no_trade() -> None:
    snap = v2_long_snap("BTC", btc_trend_4h_up=False, trend_4h_up=False, btc_trend_1h_up=True, trend_1h_up=True)
    # permission matrix also flats longs when 4h is down
    decision = check_btc_long(snap, enabled=True)
    assert not decision.fire


def test_one_confirmation_only_no_trade() -> None:
    snap = v2_long_snap("BTC", confirmation_15m={"aligned_up": False, "close": 90, "ema20": 100, "rel_volume": 0.2})
    candidate = evaluate_v2(snap, book="BTC_LONG", enabled=True)
    assert not candidate.eligible
    assert candidate.rejection_reason is RejectionReason.NO_TRADE_CONFIRMATION_1


def test_no_liq_flip_no_trade() -> None:
    snap = v2_long_snap("BTC", liquidation_flip=False, absorption_reclaim=False, liq_location=None)
    candidate = evaluate_v2(snap, book="BTC_LONG", enabled=True)
    assert not candidate.eligible
    assert candidate.rejection_reason is RejectionReason.NO_TRADE_NO_LIQUIDATION_FLIP


def test_huge_liq_without_reclaim_is_not_a_flip() -> None:
    snap = v2_long_snap(
        "BTC",
        liq_percentile=99.9,
        liq_notional=Decimal("50000000"),
        liq_significant=True,
        absorption_reclaim=False,
        liquidation_flip=False,
        reclaim_ts=None,
    )
    fields = evaluate_liquidation(snap, side="long")
    assert fields.significant
    assert liquidation_alone_is_not_enough(fields)
    candidate = evaluate_v2(snap, book="BTC_LONG", enabled=True)
    assert candidate.rejection_reason is RejectionReason.NO_TRADE_NO_LIQUIDATION_FLIP
    assert not candidate.eligible


def test_basket_rr_at_or_below_3_no_trade() -> None:
    snap = v2_long_snap("BTC", tp1=Decimal("105.5"), tp2=Decimal("106"), tp3=Decimal("106.5"))
    candidate = evaluate_v2(snap, book="BTC_LONG", enabled=True)
    assert not candidate.eligible
    assert candidate.rejection_reason is RejectionReason.NO_TRADE_LOW_RR


def test_no_sl_rejects() -> None:
    snap = v2_long_snap("BTC", stop_loss=None, last_swing_low=None)
    candidate = evaluate_v2(snap, book="BTC_LONG", enabled=True)
    assert candidate.rejection_reason is RejectionReason.NO_TRADE_INVALID_STOP


def test_sl_widen_rejects() -> None:
    assert stop_would_widen("long", Decimal("100"), Decimal("99"))
    assert reject_sl_widen("long", Decimal("100"), Decimal("99")) is RejectionReason.NO_TRADE_SL_WIDEN
    snap = v2_long_snap("BTC", current_stop=Decimal("101"), stop_loss=Decimal("100"))
    candidate = evaluate_v2(snap, book="BTC_LONG", enabled=True)
    assert candidate.rejection_reason is RejectionReason.NO_TRADE_SL_WIDEN
    engine = Engine()
    with pytest.raises(ExecutionRejected, match="NO_TRADE_SL_WIDEN"):
        engine.build_plan(
            signal(asset="BTC"),
            risk(),
            {"entry_price": Decimal("100"), "atr": Decimal("2"), "current_stop": Decimal("98")},
        )


def test_stale_liq_feed_no_trade() -> None:
    snap = v2_long_snap("BTC", liq_ts=1, timestamp=10**15)
    candidate = evaluate_v2(snap, book="BTC_LONG", enabled=True)
    assert candidate.rejection_reason is RejectionReason.NO_TRADE_DATA_STALE


def test_entry_weights_and_worst_case_risk() -> None:
    assert entry_weights() == (0.40, 0.35, 0.25)
    assert abs(sum(entry_weights(variant="50_30_20")) - 1.0) < 1e-9
    assert abs(sum(entry_weights(variant="33_33_34")) - 1.0) < 1e-9
    candidate = evaluate_v2(v2_long_snap("BTC"), book="BTC_LONG", enabled=True)
    assert candidate.eligible
    assert abs(sum(candidate.entry_weights) - 1.0) < 0.02
    assert candidate.cost_r is not None and candidate.cost_r < 1.0


def test_martingale_and_revenge_size_rejected() -> None:
    mart = evaluate_v2(v2_long_snap("BTC", martingale=True), book="BTC_LONG", enabled=True)
    revenge = evaluate_v2(v2_long_snap("BTC", revenge_sizing=True), book="BTC_LONG", enabled=True)
    streak = evaluate_v2(v2_long_snap("BTC", size_from_streak=True), book="BTC_LONG", enabled=True)
    assert mart.rejection_reason is RejectionReason.NO_TRADE_MARTINGALE
    assert revenge.rejection_reason is RejectionReason.NO_TRADE_REVENGE_SIZE
    assert streak.rejection_reason is RejectionReason.NO_TRADE_REVENGE_SIZE
    with pytest.raises(ExecutionRejected, match="NO_TRADE_MARTINGALE"):
        Engine().build_plan(
            signal(asset="BTC"),
            RiskDecision(
                approved=True,
                proposed_size=Decimal("10"),
                entry_price=Decimal("100"),
                atr=Decimal("2"),
                snapshot={"martingale": True},
            ),
        )


def test_missing_liq_treated_as_zero_must_not_pass() -> None:
    snap = v2_long_snap("BTC", liq_missing_as_zero=True)
    candidate = evaluate_v2(snap, book="BTC_LONG", enabled=True)
    assert not candidate.eligible
    assert candidate.rejection_reason is RejectionReason.NO_TRADE_DATA_STALE
    assert "missing_liq_not_zero" in candidate.missing_data or "liq_missing_treated_as_zero" in str(
        candidate.missing_data
    )


def test_out_of_order_sequence_resets() -> None:
    snap = v2_long_snap("BTC", liq_ts=START + 5, c1_ts=START + 1)
    candidate = evaluate_v2(snap, book="BTC_LONG", enabled=True)
    assert not candidate.eligible
    assert candidate.rejection_reason in {
        RejectionReason.NO_TRADE_OUT_OF_ORDER,
        RejectionReason.NO_TRADE_SETUP_EXPIRED,
    }


def test_language_policy_forbids_certainty() -> None:
    assert contains_forbidden_language("this is guaranteed")
    assert contains_forbidden_language("100%")
    assert "candidate" in sanitize_text("guaranteed fill")
    assert not contains_forbidden_language("candidate edge EV")


def test_recommendation_never_small_live_from_in_sample_pf() -> None:
    rec, reason = classify_recommendation(
        oos_n=5,
        oos_pf=0.9,
        oos_beats_baseline=False,
        data_missing=True,
        in_sample_pf=2.4,
    )
    assert rec in {"RESEARCH_MORE", "REJECT"}
    assert rec != "SMALL_LIVE_READY"


def test_default_stack_is_htf_1h_exec_15m() -> None:
    cfg = load_v2_config()
    invariants = load_invariants()
    assert cfg["stack"] == "htf_1h_exec_15m"
    assert invariants.stack == "htf_1h_exec_15m"
    assert invariants.live_execution is False
    assert "confirmation_2" not in invariants.mandatory_gates
    assert "confirmation_15m" in invariants.mandatory_gates
    candidate = evaluate_v2(v2_long_snap("BTC"), book="BTC_LONG", enabled=True)
    assert candidate.eligible
    assert candidate.extra.get("stack") == "htf_1h_exec_15m"
    assert candidate.c2_type == "15m_execution_collapsed"


def test_missing_5m_does_not_reject_htf_1h_exec_15m() -> None:
    snap = missing_5m(v2_long_snap("BTC"))
    candidate = evaluate_v2(snap, book="BTC_LONG", enabled=True, stack="htf_1h_exec_15m")
    assert candidate.eligible
    assert candidate.rejection_reason is RejectionReason.ELIGIBLE
    assert candidate.c2_type == "15m_execution_collapsed"


def test_missing_5m_still_rejects_v2_5m() -> None:
    snap = missing_5m(v2_long_snap("BTC"))
    candidate = evaluate_v2(snap, book="BTC_LONG", enabled=True, stack="v2_5m")
    assert not candidate.eligible
    assert candidate.rejection_reason in {
        RejectionReason.NO_TRADE_CONFIRMATION_2,
        RejectionReason.NO_TRADE_OUT_OF_ORDER,
        RejectionReason.NO_TRADE_DATA_STALE,
    }


def test_ablation_1h_15m_with_flip_vs_without_flip() -> None:
    with_flip = v2_long_snap("BTC")
    without_flip = v2_long_snap(
        "BTC",
        liquidation_flip=False,
        absorption_reclaim=False,
        liq_location=None,
    )
    table = ablation_table([with_flip, without_flip])
    assert table["htf_1h_exec_15m_with_flip"]["eligible_n"] == 1
    assert table["htf_1h_exec_15m_without_flip"]["eligible_n"] > table["htf_1h_exec_15m_with_flip"]["eligible_n"]
    assert table["htf_1h_exec_15m_without_flip"]["require_flip"] is False
    default = evaluate_v2(without_flip, book="BTC_LONG", enabled=True)
    assert default.rejection_reason is RejectionReason.NO_TRADE_NO_LIQUIDATION_FLIP
