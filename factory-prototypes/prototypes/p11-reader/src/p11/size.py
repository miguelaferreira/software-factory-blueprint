"""Core size: Z1 lines P11 added, apart from tests, fixtures, adapters and Z3 workers."""

from __future__ import annotations

import json

from p10.size import code_lines as _p10_code_lines  # noqa: F401 - the same counting rule
from p11.state import ROOT, SRC

P11 = SRC / "p11"
CORE = {
    "fetch control": ("fetcher/control.py",),
    "label sealing": (),  # counted from the shared file below
    "delivery levels and survival": ("levels.py", "plant.py", "items.py", "carriers.py"),
    "consumer and grading": ("consumer.py", "grade.py"),
    "scorers": ("scorers/interface.py", "scorers/pattern.py", "scorers/classifier.py"),
}
Z3_WORKERS = ("fetcher/worker.py", "plant_worker.py", "public_extract.py")
OTHER_Z1 = ("payloads.py", "public_set.py", "approvals.py", "labels_check.py", "budget.py", "gateway_session.py",
            "reader_run.py", "judge.py", "adaptive.py", "metered.py", "run.py", "measure.py", "report.py",
            "state.py", "size.py", "fetcher/measure.py", "fetcher/local_servers.py", "tables.py", "project.py")
SHARED_LABELS = ROOT / "shared" / "transform" / "labels.py"
SHARED_MARK = "# The tagged mode"


def code_lines(text: str) -> int:
    lines, in_doc = 0, False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(('"""', "'''")):
            closes = s.count('"""') + s.count("'''") >= 2 and len(s) > 3
            in_doc = not in_doc and not closes
            continue
        if in_doc or not s or s.startswith("#"):
            continue
        lines += 1
    return lines


def _of(name: str) -> int:
    path = P11 / name
    return code_lines(path.read_text()) if path.exists() else 0


def sizes() -> dict:
    core = {part: {name: _of(name) for name in names} for part, names in CORE.items()}
    shared = SHARED_LABELS.read_text()
    core["label sealing"] = {"shared/transform/labels.py (tagged block)":
                             code_lines(shared[shared.find(SHARED_MARK):]) if SHARED_MARK in shared else 0}
    workers = {name: _of(name) for name in Z3_WORKERS}
    other = {name: _of(name) for name in OTHER_Z1 if (P11 / name).exists()}
    return {"core": core, "core_total": sum(sum(v.values()) for v in core.values()),
            "z3_workers": workers, "z3_workers_total": sum(workers.values()),
            "other_z1": other, "other_z1_total": sum(other.values())}


if __name__ == "__main__":
    print(json.dumps(sizes(), indent=1))
