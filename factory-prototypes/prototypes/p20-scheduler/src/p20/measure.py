"""P20's measurements that need no operator: `python -m p20.measure <what> [runtime]`.

  simulate      M1, M2 and M8 on the injected clock, and core size
  real-profile  M1 on the real clock: 2-minute stub cells, 2 slots, about 30 minutes, set against the simulation
  health        M7: the readings 10 times on one release, then with each planted regression
  self-test     M8: the whole self-test flow once, from an installed copy, capped at 30 minutes
Each writes a signed record under docs/measurements/p20-scheduler.
"""

from __future__ import annotations

import json
import random
import shutil
import sys
import tempfile
import time
from pathlib import Path

from p20 import checkpoint as cp, records, selftest, simulate as sim, size
from p20.scheduler import HELD

STRATEGIES = (cp.DRAIN, cp.NATURAL_GAP, cp.STOP_AND_REQUEUE)
LIMIT_S = 900
REAL_PROFILE = sim.Profile("2-minute", 120.0, 2, 0.9)
# Podman cells reach the host through a relay and P1's control plane runs one relayed cell at a time (0010): one slot there.
REAL_SLOTS = {"podman": 1}
REAL_RUN_S, REAL_ASK_EVERY_S, REAL_HOLD_S = 30 * 60, 240, 5
HEALTH_RUNS = 10


def simulate() -> dict:
    started = time.monotonic()
    rows = [sim.checkpoint_waits(profile, strategy, limit_s=LIMIT_S) for profile in sim.profiles() for strategy in STRATEGIES]
    m8_profile = sim.Profile("10-minute", 600.0, 2, 0.5)
    self_test_s = [300.0, 1800.0]
    m8 = [sim.self_test_delay(p, choice, seconds) for p in (m8_profile, sim.Profile("30-minute", 1800.0, 2, 0.9))
          for choice in ("nightly", "midday", "empty-queue") for seconds in self_test_s]
    drain = [r for r in rows if r["strategy"] == cp.DRAIN]
    ratio = sorted(r["wait_s"]["max"] / r["median_cell_s"] for r in drain)
    summary = {"drain_longest_wait_over_median_cell": {"min": round(ratio[0], 2), "max": round(ratio[-1], 2)},
               "drain_share_under_limit_by_cell_minutes": {
                   str(int(m)): [r["share_under_limit"] for r in drain if r["median_cell_s"] == m * 60] for m in (2, 10, 30, 60)}}
    metrics = {"M1_M2_rows": rows, "M8_rows": m8, "summary": summary, "pause_limit_s": LIMIT_S,
               "from_p1": {"sigma_of_log_duration": sim.P1_SIGMA, "median_cell_s": sim.P1_MEDIAN_S, "usd_per_cell_s": sim.P1_USD_PER_CELL_S,
                           "cells": sim.P1_CELLS}, "core_size": size.measure(), "wall_s": round(time.monotonic() - started, 1)}
    path = records.write("M1-M2-M8", "simulated-workloads", metrics, records.conditions())
    print(f"wrote {path}")
    return metrics


def _runtime(name: str):
    from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
    from adapters.sandbox.podman.adapter import PodmanRuntime
    return {AppleContainerRuntime.name: AppleContainerRuntime, PodmanRuntime.name: PodmanRuntime}[name]()


def real_profile(runtime_name: str, run_s: float = REAL_RUN_S) -> dict:
    """The 2-minute profile with real stub cells on the real clock, the drain strategy, a request every few minutes."""
    from p20 import realcells
    from p20.clock import RealClock
    from p20.scheduler import Scheduler
    from p20.workstore import MemoryWork
    profile = sim.Profile(REAL_PROFILE.name, REAL_PROFILE.median_cell_s, REAL_SLOTS.get(runtime_name, REAL_PROFILE.slots), REAL_PROFILE.load)
    session = realcells.session(runtime_name, "p20-real-profile")
    clock = RealClock()
    workers = realcells.RealWorkers(session.plane, session.cell_image, clock)
    scheduler = Scheduler("operator", "real", sim.sim_policy(profile, pause_limit_s=LIMIT_S), clock, workers, MemoryWork(clock))
    rng = random.Random("p20-real-profile")
    start = clock.now()
    arrivals = sim.task_arrivals(profile, rng, start, start + run_s)
    asks = [start + 120 + k * REAL_ASK_EVERY_S + rng.random() * 60 for k in range(int((run_s - 180) // REAL_ASK_EVERY_S))]
    release_at = None
    overhead = []
    try:
        while clock.now() < start + run_s or scheduler.busy() or scheduler.seeking is not None:
            now = clock.now()
            while arrivals and arrivals[0][0] <= now:
                scheduler.submit([arrivals.pop(0)[1]])
            if asks and asks[0] <= now and scheduler.seeking is None and scheduler.book.machine == "working":
                asks.pop(0)
                scheduler.seek(cp.DRAIN)
            scheduler.tick()
            if scheduler.book.machine == "held":
                release_at = release_at or clock.now() + REAL_HOLD_S
                if clock.now() >= release_at:
                    scheduler.release()
                    release_at = None
            if clock.now() > start + run_s + 1200:
                break
            time.sleep(0.5)
        overhead = [round(end.elapsed_s - scheduler.tasks[end.task].cell_s, 2) for end in workers.ends if end.task in scheduler.tasks and not end.not_started]
    finally:
        workers.close()
        session.close()
    reached = [s for s in scheduler.searches if s.outcome == HELD]
    simulated = sim.checkpoint_waits(profile, cp.DRAIN, requests=200, limit_s=LIMIT_S)
    low, high = simulated["wait_s"]["p10"], simulated["wait_s"]["p90"]
    real = sim.spread([s.wait_s for s in reached])
    not_started = sum(1 for end in workers.ends if end.not_started)
    metrics = {"profile": {"median_cell_s": profile.median_cell_s, "slots": profile.slots, "load": profile.load, "run_s": run_s},
               "cells_not_started": not_started,
               "requests": len(scheduler.searches), "reached": len(reached), "wait_s": real,
               "idle_slot_min": sim.spread([s.idle_slot_s / 60 for s in scheduler.searches]),
               "cell_overhead_s": sim.spread(overhead), "tasks_done": len(scheduler.done),
               "simulation": {"wait_s": simulated["wait_s"], "requests": simulated["requests"]},
               "real_median_inside_simulated_p10_to_p90": bool(real.get("n")) and low <= real["median"] <= high,
               "gate_phase": "a timer of 15% of the cell's median; real gates are timed by the health readings"}
    path = records.write("M1-real", f"real-profile-{runtime_name}", metrics, records.conditions(_runtime(runtime_name), clock="real"))
    print(f"wrote {path}")
    return metrics


# -- M7: planted regressions ------------------------------------------------------------------------------------------------

GATE_RUNNER = "runner/prototypes/p14-gate-core/src/p14/pipeline.py"
VERIFIER = "runner/prototypes/p18-confirmation-flow/src/p18/verifier.py"
CELL_INIT = "extra/shared/cell/cell-init.sh"
COUNTER_CHECK = "if key.counter == policy.COUNTER_MONOTONIC and signature.counter <= counters.get(key.fingerprint, -1):"


def planted(tree: dict[str, bytes]) -> dict[str, dict[str, bytes]]:
    """Three releases, each this checkout's tree with one planted regression."""
    def edit(path: str, old: str, new: str) -> dict[str, bytes]:
        text = tree[path].decode()
        if old not in text:
            raise RuntimeError(f"cannot plant a regression in {path}: the line it replaces is gone")
        return tree | {path: text.replace(old, new, 1).encode()}
    began = "    began = time.monotonic()\n    policy = env.store.policy"
    slow_gate = edit(GATE_RUNNER, began, began.replace("\n", "\n    time.sleep(4)  # planted regression (P20 M7)\n", 1))
    return {"a sleep of 4 s in the gate runner": slow_gate,
            "one corpus case broken (the counter check is gone)": edit(VERIFIER, COUNTER_CHECK, "if False:  # planted regression (P20 M7)"),
            "a slower image (a sleep of 3 s in the cell's init)": edit(CELL_INIT, "#!/bin/sh\n", "#!/bin/sh\nsleep 3  # planted regression (P20 M7)\n")
            if tree[CELL_INIT].startswith(b"#!/bin/sh\n") else edit(CELL_INIT, "\n", "\nsleep 3  # planted regression (P20 M7)\n")}


def health(runtime_name: str, runs: int = HEALTH_RUNS) -> dict:
    from p18 import build
    from p20 import readings as rd
    tree = build.tree()
    work = Path(tempfile.mkdtemp(prefix="p20-health-"))
    try:
        base = _copy(tree, work / "base")
        base_runs = []
        for n in range(runs):
            base_runs.append(selftest.take_readings(base, runtime_name, 900))
            print(f"base run {n + 1}/{runs}: {json.dumps(base_runs[-1], sort_keys=True)[:300]}", flush=True)
        spread = {name: {"min": low, "max": high, "n": n, "relative_range": round((high - low) / high, 3) if high else 0.0}
                  for name, (low, high, n) in rd.spread_of(base_runs).items()}
        found = {}
        for label, candidate in planted(tree).items():
            copy = _copy(candidate, work / f"planted-{len(found)}")
            after = [selftest.take_readings(copy, runtime_name, 1200) for _ in range(2)]
            marked = [sorted(name for name, mark in rd.marks(base_runs, run).items() if mark == rd.MARK) for run in after]
            found[label] = {"runs": after, "marked": marked, "caught_by_every_run": sorted(set(marked[0]).intersection(*marked[1:])),
                            "self_test_would_fail": [not rd.healthy(run) for run in after]}
            print(f"{label}: marked {marked}", flush=True)
        again = selftest.take_readings(base, runtime_name, 900)
        metrics = {"runs": runs, "base_runs": base_runs, "spread": spread, "planted": found,
                   "false_marks_on_an_11th_unchanged_run": sorted(n for n, m in rd.marks(base_runs, again).items() if m == rd.MARK)}
    finally:
        shutil.rmtree(work, ignore_errors=True)
    path = records.write("M7", f"health-readings-{runtime_name}", metrics, records.conditions(_runtime(runtime_name), clock="real"))
    print(f"wrote {path}")
    return metrics


def _copy(tree: dict[str, bytes], folder: Path) -> Path:
    from p14.store import ROOT
    from p18 import build
    build.checkout_of(tree, folder)
    (folder / ".factory").mkdir(exist_ok=True)
    if (ROOT / ".factory" / "environments").is_dir():
        (folder / ".factory" / "environments").symlink_to(ROOT / ".factory" / "environments", target_is_directory=True)
    return folder


def self_test(runtime_name: str) -> dict:
    from p18 import build
    work = Path(tempfile.mkdtemp(prefix="p20-self-test-"))
    try:
        result = selftest.run(_copy(build.tree(), work / "copy"), "measured", runtime=runtime_name, flow=selftest.FULL, cap_s=1800.0)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    path = records.write("M8-self-test", f"self-test-{runtime_name}", result, records.conditions(_runtime(runtime_name), clock="real"))
    print(f"wrote {path}")
    return result


def main(argv: list[str]) -> int:
    what = argv[0] if argv else "simulate"
    runtime = argv[1] if len(argv) > 1 and argv[1] else "apple-container"
    result = {"simulate": simulate, "real-profile": lambda: real_profile(runtime), "health": lambda: health(runtime),
              "self-test": lambda: self_test(runtime)}[what]()
    print(json.dumps(result.get("summary", {k: v for k, v in result.items() if k not in ("base_runs", "M1_M2_rows", "M8_rows", "planted", "suites")}),
                     indent=1)[:3000])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
