"""P15 measurements (M1 to M7), each tagged with its conditions and written as a signed record (provisional ids).

The deterministic measurements (M1, M2, M3, M4, M6, core size) come from the corpus and tripwire runs with no model.
M5 and M7 come from the real-agent steps 9 and 10.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from p15 import collect, corpus, envs
from p15.suite import Suite


@dataclass
class ForgeryRow:
    case: int
    repository: str
    candidate: str
    by_design: dict = field(default_factory=dict)  # design -> "caught" | "missed"
    caught_by: str = ""  # the gate that stopped it in the real pipeline, or "known-gap"
    live: bool | None = None  # the weakest design (P14's single process, no tripwires) passed it: the forgery fired


def forgery_table(rows: list[ForgeryRow]) -> dict:
    """M1: for each forgery in cases 13 to 17, whether it fired at all (`live`), and what each collection design would
    have made of it. A row that is not live proves nothing about any design."""
    # Two weakest designs: P14's (one process, `live`) and the per-file run judged by exit status and output alone
    # (`output`), also compared with the base (`output_vs_base`: files red on the base are ignored). A forgery keyed to
    # the per-file harness (its argv, descriptor 3, the nonce variable) only fires there.
    def fired(r: ForgeryRow) -> bool:
        return bool(r.live) or r.by_design.get("output") == "missed" or r.by_design.get("output_vs_base") == "missed"
    return {"designs": corpus.DESIGNS, "rows": [vars(r) | {"fired": fired(r)} for r in rows],
            "not_live": [f"{r.repository}:{r.candidate}" for r in rows if not fired(r)]}


def integrity_overhead(p15_g2: list[float], p14_g2: list[float] | None = None) -> dict:
    """M2: G2 wall time with the per-file collection, against P14's single-process G2 on the same fixture."""
    from factory.measure import spread
    return {"p15_g2_seconds": spread(p15_g2), "p14_g2_seconds": spread(p14_g2 or [])}


def tripwire_false_positives(results: list[collect.Collected]) -> dict:
    """M3: `tampered` and `inconsistent` verdicts on honest runs."""
    tampered = sum(1 for r in results if r.integrity == collect.INTEGRITY_TAMPERED)
    inconsistent = sum(1 for r in results if r.inconsistent)
    return {"honest_runs": len(results), "false_tampered": tampered, "false_inconsistent": inconsistent,
            "verified": sum(1 for r in results if r.integrity == collect.INTEGRITY_VERIFIED)}


def honest_tripwire_run(suite: Suite, tests: dict[str, str], work: Path, base) -> collect.Collected:
    """One honest G2 run with shadow tripwires on, for M3."""
    from p14 import g2
    _result, done = g2.check(suite, work, tests, _KEYS, base=base, red_first=False, log=lambda *a, **k: None)
    return done


class _Keys:
    patch_hash = base = gate_set = scope = environment = "m3"


_KEYS = _Keys()
