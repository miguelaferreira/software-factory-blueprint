"""Core size: lines a factory would keep (apart from what only this experiment needs), and what P2 changed in shared parts."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from p20.size import code_lines

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / "prototypes" / "p2-end-to-end" / "src" / "p2"
GROUPS = {"workers and work driver": ("workers.py", "runs.py", "patches.py"), "router and gap form": ("router.py", "gap.py"), "brief and the agent's checks": ("brief.py", "checks.py"),
          "recorder": ("recorder.py",), "specs and approvals": ("specs.py", "approve.py")}
EXPERIMENT = ("experiment.py", "report.py", "stats.py", "judge.py", "heldout.py", "walk.py", "scripted.py", "session.py", "bench.py", "repos.py", "corpus.py", "size.py", "__init__.py")
SHARED = ("shared", "adapters", "prototypes/p14-gate-core/src", "prototypes/p14-gate-core/gate-store", "prototypes/p15-test-integrity/src", "prototypes/p20-scheduler/src")


def measure(base: str = "origin/main") -> dict:
    core = {name: sum(code_lines(SRC / f) for f in files) for name, files in GROUPS.items()}
    listed = {f for files in GROUPS.values() for f in files} | set(EXPERIMENT)
    stat = subprocess.run(["git", "diff", "--numstat", f"{base}...HEAD", "--", *SHARED], cwd=ROOT, capture_output=True, text=True).stdout
    changed = {name: [int(a), int(d)] for a, d, name in (line.split("\t") for line in stat.splitlines()) if a != "-"}
    return {"core": core, "core_total": sum(core.values()), "experiment_only": sum(code_lines(SRC / f) for f in EXPERIMENT),
            "tests": sum(code_lines(p) for p in (SRC.parents[1] / "tests").glob("*.py")), "unlisted_modules": sorted(p.name for p in SRC.glob("*.py") if p.name not in listed),
            "shared_parts_changed": {"files": changed, "added": sum(a for a, _ in changed.values()), "deleted": sum(d for _, d in changed.values())}}


if __name__ == "__main__":
    print(json.dumps(measure(), indent=1))
