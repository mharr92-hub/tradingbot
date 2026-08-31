"""Integration tests for regime_history persistence."""
from __future__ import annotations

import json

from src.data.store import Store
from src.indicators.regime import Regime, RegimeClassifier, RegimeSnapshot


def test_regime_persistence(tmp_path) -> None:
    db_path = tmp_path / "hype.db"
    snapshot = RegimeSnapshot(
        ts_ms=1_700_000_000_000,
        asset="HYPE",
        structure_score=90,
        btc_trend_up=True,
        eth_trend_up=True,
        btc_momentum_24h=0.03,
        eth_momentum_24h=0.01,
        volatility_relative=1.8,
        squeeze_released=True,
        bb_width_percentile=0.1,
        buyback_strength=0.7,
    )

    with Store(db_path) as store:
        result = RegimeClassifier().classify_and_persist(snapshot, store)
        rows = store.read_regime_history(snapshot.ts_ms, snapshot.ts_ms)
        raw = store.conn.execute(
            "SELECT ts_ms, asset, regime, composite, structure, btc_alignment, "
            "vol_expansion, buyback, reason_codes, snapshot_json "
            "FROM regime_history WHERE ts_ms = ?",
            (snapshot.ts_ms,),
        ).fetchone()

    assert result.regime == Regime.STRONG_BULL
    assert len(rows) == 1
    assert rows[0].asset == "HYPE"
    assert rows[0].regime == "STRONG_BULL"
    assert rows[0].reason_codes
    assert raw["asset"] == "HYPE"
    assert raw["regime"] == "STRONG_BULL"
    assert json.loads(raw["reason_codes"])
    assert json.loads(raw["snapshot_json"])["ts_ms"] == snapshot.ts_ms


def test_regime_persistence_includes_reason_codes(tmp_path) -> None:
    db_path = tmp_path / "hype.db"
    snapshot = RegimeSnapshot(
        ts_ms=1_700_000_005_000,
        asset="HYPE",
        structure_score=95,
        btc_trend_up=True,
        eth_trend_up=True,
        volatility_relative=2.0,
        hype_liq_cluster_usd_1h=12_000_000,
    )

    with Store(db_path) as store:
        result = RegimeClassifier().classify_and_persist(snapshot, store)
        row = store.conn.execute(
            "SELECT reason_codes, snapshot_json FROM regime_history WHERE ts_ms = ?",
            (snapshot.ts_ms,),
        ).fetchone()

    reasons = json.loads(row["reason_codes"])
    assert result.regime == Regime.RISK_OFF
    assert "risk_off:hype_liq_cluster_usd_1h" in reasons
    assert json.loads(row["snapshot_json"])["hype_liq_cluster_usd_1h"] == 12_000_000
