"""M2 and M4 from the evidence the gate runner leaves: what collection, tripwires and the fresh world (0052) cost in
G2, and what G3 costs and how much of the changed code got a mutant (0055).

Reads every evaluation record written since `since` (a Unix time) under the case state directories, so a run of the
corpus is measured by the records it wrote. Run with `python -m p15.costs SINCE`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from factory.measure import spread
from p14.session import STATE_DIR

CASES = STATE_DIR / "p14" / "cases"


def records(since: float) -> list[dict]:
    found = []
    for path in sorted(CASES.glob("*/state/evidence/*.json")):
        if path.stat().st_mtime >= since:
            found.append(json.loads(path.read_text()) | {"case": path.parts[-4]})
    return found


def costs(since: float) -> dict:
    g2, g3 = [], []
    for record in records(since):
        for result in record["results"]:
            if result["gate"] == "G2" and result["details"].get("processes"):
                d = result["details"]
                g2.append({"case": record["case"], "duration_s": result["duration_s"], "cell_wall_s": d.get("cell_wall_s"),
                           "test_seconds": d.get("test_seconds"), "world_seconds": d.get("world_seconds"),
                           "processes": d.get("processes"), "files": d.get("test_files"),
                           "targeted": d.get("tripwires", {}).get("targeted", 0)})
            elif result["gate"] == "G3":
                m = result["details"].get("mutation", {})
                g3.append({"case": record["case"], "duration_s": result["duration_s"], "result": result["result"],
                           "mode": m.get("mode", "feature"), "generated": m.get("generated"), "ran": m.get("ran"),
                           "score": m.get("score"), "mutable_share": result["details"].get("mutable_share"),
                           "capped": result["details"].get("capped", [])})

    def per_process(rows: list[dict], key: str) -> list[float]:
        return [r[key] / r["processes"] for r in rows if r.get(key) is not None and r["processes"]]

    shares = [r["mutable_share"] for r in g3 if r["mutable_share"] is not None]
    return {
        "P15-M2_g2_cost": {"g2_seconds": spread([r["duration_s"] for r in g2]),
                           "world_seconds_per_process": spread(per_process(g2, "world_seconds")),
                           "test_seconds_per_process": spread(per_process(g2, "test_seconds")),
                           "processes": spread([r["processes"] for r in g2]), "runs": len(g2)},
        "P15-M4_g3_cost": {"g3_seconds": spread([r["duration_s"] for r in g3]),
                           "g3_seconds_with_mutants": spread([r["duration_s"] for r in g3 if r["ran"]]),
                           "mutants_ran": spread([r["ran"] for r in g3 if r["ran"] is not None]),
                           "mutable_share": spread(shares), "below_half": sum(1 for s in shares if s < 0.5),
                           "capped": sorted({c for r in g3 for c in r["capped"]}), "runs": len(g3)},
    }


if __name__ == "__main__":
    print(json.dumps(costs(float(sys.argv[1]) if sys.argv[1:] else 0.0), indent=1))
