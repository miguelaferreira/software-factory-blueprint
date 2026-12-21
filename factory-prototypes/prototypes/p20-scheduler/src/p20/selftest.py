"""The self-test flow (0116 point 1): the factory's own suites for a release, run from its installed copy, alone.

`run(copy, reason, ...)` is what a machine's `self_test_fn` calls; the scheduler calls it only in the machine state
`self-test`, which the rules allow only with nothing else running. The `short` flow is the health readings (a real
cell, a real gate run, the verifier, a subset of the corpus). The `full` flow runs the P1 stub suite and the P14, P15
and P18 corpora first. A run stops at the cap and says what it did not reach. Self-test decoys and canaries are made by
those suites inside their own cells and workspaces; nothing here writes into a task's workspace.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from p20 import readings as rd

SHORT, FULL, HOST = "short", "full", "host-only"
P1_MARKER = "container and not real_agent and not calibration and not host_exposure and not forged_source"
SUITES = (
    ("p1-stub-suite", ["prototypes/p1-containment", "-m", P1_MARKER]),
    ("p14-corpus", ["prototypes/p14-gate-core/tests/test_gate_corpus.py"]),
    ("p15-corpus", ["prototypes/p15-test-integrity/tests/test_gate_corpus.py"]),
    ("p18-corpus", ["prototypes/p18-confirmation-flow/tests/test_gate_corpus.py"]),
)
COUNT = re.compile(r"(\d+) (passed|failed|errors?|skipped)")
NOT_INHERITED = ("FACTORY_RECORD", "PYTHONPATH")
# What exists only in a self-test's own cells (0116 point 2): the names P1's and P15's suites plant. A normal task's
# workspace is checked against this list before its cell starts.
SELF_TEST_ONLY = (".factory-plant", "canary", "decoy", "tripwire-seed", ".factory-canary")


def workspace_problem(names: list[str]) -> str:
    """"" if none of a workspace's file names is a self-test decoy or canary, else the first that is."""
    return next((name for name in names if any(mark in name.lower() for mark in SELF_TEST_ONLY)), "")


def _env(runtime: str) -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in NOT_INHERITED} | {"FACTORY_RUNTIME": runtime}


def _pytest(args: list[str], runtime: str, timeout: float, cwd: Path) -> tuple[str, bool]:
    from p18 import replay
    return replay._pytest([*args, "-q", "-p", "no:cacheprovider"], _env(runtime), timeout, cwd)


def take_readings(copy: Path, runtime: str, timeout: float, host_only: bool = False) -> dict:
    """The readings, taken by a process started in the installed copy, so what it times is that release's code."""
    try:
        paths = [copy, copy / "shared", copy / "shared" / "stub_agent", *sorted((copy / "prototypes").glob("*/src"))]
        env = _env(runtime) | {"PYTHONPATH": os.pathsep.join(str(p) for p in paths)}  # only the copy's code
        proc = subprocess.run([sys.executable, "-m", "p20.readings", "--runtime", runtime, *(["--host-only"] if host_only else [])], cwd=copy, env=env, capture_output=True,
                              text=True, timeout=max(1.0, timeout))
    except subprocess.TimeoutExpired:
        return {"capped": 1}
    line = next((ln for ln in reversed(proc.stdout.splitlines()) if ln.startswith("READINGS ")), "")
    return json.loads(line[len("READINGS "):]) if line else {"readings_failed": 1, "why": (proc.stderr or proc.stdout)[-400:]}


def run(copy: Path, reason: str, *, runtime: str = "apple-container", flow: str = SHORT, cap_s: float = 1800.0) -> dict:
    started = time.monotonic()
    suites, not_reached, passed, capped = {}, [], True, False
    if flow == FULL:
        for name, args in SUITES:
            left = cap_s - (time.monotonic() - started)
            if left < 30:
                not_reached.append(name)
                capped = True
                continue
            began = time.monotonic()
            output, late = _pytest(args, runtime, left, copy)
            counts = {word.rstrip("s") if word.startswith("error") else word: int(n) for n, word in COUNT.findall(output.strip().splitlines()[-1] if output.strip() else "")}
            suites[name] = counts | {"wall_s": round(time.monotonic() - began, 1), "capped": late}
            capped = capped or late
            passed = passed and not late and not counts.get("failed") and not counts.get("error") and counts.get("passed", 0) > 0
    left = cap_s - (time.monotonic() - started)
    readings = take_readings(copy, runtime, left, host_only=flow == HOST) if left > 30 else {"capped": 1}
    if readings.get("capped"):
        capped = True
        not_reached.append("readings")
    elif readings.get("readings_failed"):
        passed = False
    else:
        passed = passed and rd.healthy(readings)
        if "p1-stub-suite" in suites:
            readings["stub_suite_passed"] = suites["p1-stub-suite"].get("passed", 0)
    return {"passed": passed and not capped if flow != FULL else passed, "capped": capped, "wall_s": round(time.monotonic() - started, 1), "flow": flow,
            "runtime": runtime, "reason": reason, "suites": suites, "not_reached": not_reached, "readings": readings}
