"""Strategic V2 invariants. Confidence cannot relax them."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_V2_PATH = Path("config/v2.yaml")


@dataclass(frozen=True)
class V2Invariants:
    """Locked constitution flags loaded from config, not buried in call sites."""

    direction_policy: bool
    mandatory_gates: tuple[str, ...]
    entry_ladder_rungs: int
    tp_rungs: int
    never_widen_sl: bool
    min_net_basket_rr_after_costs: float
    data_integrity_fail_closed: bool
    missing_liq_is_not_zero: bool
    no_martingale: bool
    no_add_to_loser: bool
    no_revenge_sizing: bool
    no_size_from_streak: bool
    no_size_from_confidence: bool
    no_fomo_chase: bool
    liquidation_alone_never_triggers: bool
    live_execution: bool
    paper_only: bool
    stack: str
    raw: dict[str, Any]


def load_v2_config(path: Path | str | None = None) -> dict[str, Any]:
    """Load ``config/v2.yaml``. Missing file → empty dict (callers fail closed)."""

    target = DEFAULT_V2_PATH if path is None else Path(path)
    if not target.exists():
        return {}
    loaded = yaml.safe_load(target.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, dict) else {}


def load_invariants(path: Path | str | None = None) -> V2Invariants:
    """Parse strategic invariant flags. Defaults are the locked constitution."""

    cfg = load_v2_config(path)
    block = cfg.get("invariants", cfg) if isinstance(cfg.get("invariants", cfg), dict) else {}
    gates = block.get(
        "mandatory_gates",
        ["htf", "confirmation_15m", "liquidation_flip", "net_basket_rr", "structural_sl", "data_quality"],
    )
    return V2Invariants(
        direction_policy=bool(block.get("direction_policy", True)),
        mandatory_gates=tuple(str(item) for item in gates),
        entry_ladder_rungs=int(block.get("entry_ladder_rungs", 3)),
        tp_rungs=int(block.get("tp_rungs", 3)),
        never_widen_sl=bool(block.get("never_widen_sl", True)),
        min_net_basket_rr_after_costs=float(block.get("min_net_basket_rr_after_costs", 3.0)),
        data_integrity_fail_closed=bool(block.get("data_integrity_fail_closed", True)),
        missing_liq_is_not_zero=bool(block.get("missing_liq_is_not_zero", True)),
        no_martingale=bool(block.get("no_martingale", True)),
        no_add_to_loser=bool(block.get("no_add_to_loser", True)),
        no_revenge_sizing=bool(block.get("no_revenge_sizing", True)),
        no_size_from_streak=bool(block.get("no_size_from_streak", True)),
        no_size_from_confidence=bool(block.get("no_size_from_confidence", True)),
        no_fomo_chase=bool(block.get("no_fomo_chase", True)),
        liquidation_alone_never_triggers=bool(block.get("liquidation_alone_never_triggers", True)),
        live_execution=bool(cfg.get("live_execution", False)),
        paper_only=bool(cfg.get("paper_only", True)),
        stack=str(cfg.get("stack") or "htf_1h_exec_15m"),
        raw=cfg,
    )


def cannot_relax_with_confidence(invariants: V2Invariants, *, confidence: float | None) -> None:
    """No-op guard: confidence is ignored. Exists so call sites cannot 'skip if 90'. """

    del confidence
    if not invariants.direction_policy:
        raise ValueError("direction_policy invariant cannot be disabled")
    if invariants.live_execution:
        raise ValueError("live_execution must stay false until evidence exists")
    if invariants.min_net_basket_rr_after_costs < 3.0:
        raise ValueError("min_net_basket_rr_after_costs cannot be relaxed below 3.0")
    if invariants.entry_ladder_rungs != 3 or invariants.tp_rungs != 3:
        raise ValueError("entry/TP ladder rungs are locked at 3")
