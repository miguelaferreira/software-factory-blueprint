"""Core size: Z1 lines added for the scheduler, notifier, sync and routines, apart from tests and adapters."""

from __future__ import annotations

import json
from pathlib import Path

from p14.store import ROOT

SRC = ROOT / "prototypes" / "p20-scheduler" / "src" / "p20"
GROUPS = {
    "scheduler": ("scheduler.py", "states.py", "checkpoint.py", "event_table.py", "planner_stub.py", "clock.py", "policy.py", "workers.py", "control.py"),
    "work state (claims, inbox, pause)": ("work.py", "workstore.py"),
    "notifier": ("notify.py",),
    "sync, pull approval, rollback, operator command": ("sync.py", "session.py", "cli.py"),
    "routines": ("routines.py",),
    "self-test and readings": ("selftest.py", "readings.py"),
}
NOT_CORE = {"measure and simulation": ("simulate.py", "measure.py", "records.py", "size.py", "realcells.py", "opsession.py", "scratch.py", "__init__.py")}
ADAPTERS = ("adapters/work_state", "adapters/notifier")


def code_lines(path: Path) -> int:
    """Lines that are not blank and not only a comment. Docstrings count: they are how the rules are stated."""
    return sum(1 for line in path.read_text().splitlines() if line.strip() and not line.strip().startswith("#"))


def measure() -> dict:
    found = {name: sum(code_lines(SRC / f) for f in files if (SRC / f).is_file()) for name, files in GROUPS.items()}
    listed = {f for files in (*GROUPS.values(), *NOT_CORE.values()) for f in files}
    unlisted = sorted(p.name for p in SRC.glob("*.py") if p.name not in listed)
    return {"core": found, "core_total": sum(found.values()),
            "not_core": {name: sum(code_lines(SRC / f) for f in files if (SRC / f).is_file()) for name, files in NOT_CORE.items()},
            "adapters": sum(code_lines(p) for folder in ADAPTERS for p in (ROOT / folder).rglob("*.py")),
            "tests": sum(code_lines(p) for p in (SRC.parents[1] / "tests").glob("*.py")), "unlisted_modules": unlisted}


if __name__ == "__main__":
    print(json.dumps(measure(), indent=1))
