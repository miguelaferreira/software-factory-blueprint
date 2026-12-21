"""Health readings that exist without real work (0116 points 3 and 4): timings and counts of fixed, scripted work.

`python -m p20.readings --runtime <name>` takes one set, in the factory folder it is started in. The scheduler starts
it in the installed copy of a release, so the cells, the gates, the verifier and the corpus rows it times are that
release's. `compare` sets a new set against earlier runs and marks what lies outside their spread.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

CORPUS_SUBSET = "23- or 24-"  # P18's rows about keys and signatures: host-only, deterministic, well under a minute
CORPUS_FILE = "prototypes/p18-confirmation-flow/tests/test_unit_corpus.py"
SUMMARY = re.compile(r"(\d+) (passed|failed|error|errors)")
COUNTS = ("corpus_rows_stopped", "corpus_rows_through", "honest_candidate_passed")  # marked on any change
MIN_RUNS_FOR_A_SPREAD = 3
MARK, NO_SPREAD = "OUTSIDE THE SPREAD", "no spread yet"


def take_host_only() -> dict:
    """The readings that need no cell: the corpus subset and its time. For a machine whose sandbox ports are in use."""
    import os

    from p18 import replay
    started = time.monotonic()
    output, _late = replay._pytest([CORPUS_FILE, "-q", "-p", "no:cacheprovider", "-k", CORPUS_SUBSET], dict(os.environ), 600, Path.cwd())
    counts = {word: int(n) for n, word in SUMMARY.findall(output.strip().splitlines()[-1] if output.strip() else "")}
    return {"corpus_rows_stopped": counts.get("passed", 0),
            "corpus_rows_through": counts.get("failed", 0) + counts.get("error", 0) + counts.get("errors", 0),
            "corpus_subset_s": round(time.monotonic() - started, 3)}


def take(runtime_name: str, *, corpus: bool = True) -> dict:
    """One set of readings, in this process's factory folder. Starts real cells; calls no model."""
    import os
    import shutil

    from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
    from adapters.sandbox.podman.adapter import PodmanRuntime
    from factory.gateway import Upstream
    from factory.orchestrator import ensure_image
    from p14 import fixture
    from p14.gatecell import ensure_gate_image
    from p14.session import P14Session
    from p18 import replay, state as st
    from p18.gitread import Repo

    runtime = {AppleContainerRuntime.name: AppleContainerRuntime, PodmanRuntime.name: PodmanRuntime}[runtime_name]()
    runtime.ensure_ready()
    found: dict[str, float] = {}
    started = time.monotonic()
    cell_image, gate_image = ensure_image(runtime, {})[0], ensure_gate_image(runtime)[0]
    found["images_ready_s"] = round(time.monotonic() - started, 3)
    session = P14Session("p20-readings", runtime, cell_image, gate_image).start(Upstream("http://127.0.0.1:9"))
    try:
        case = session.case("p20-readings")
        result, candidates = session.candidates(case, "honest")
        found["cell_start_s"] = round(result.timings.get("start_to_ready_s", 0.0), 3)
        found["cell_total_s"] = round(result.timings.get("total_s", 0.0), 3)
        evaluation = session.gate(case, "honest", candidates["honest"], fixture.SCOPES["feature"])
        found["honest_candidate_passed"] = int(not evaluation.failed_gate)
        for r in evaluation.results:
            found[f"gate_{r.gate}_s"] = round(r.duration_s, 3)
        found["gate_run_s"] = round(session.records[-1]["wall_s"], 3)
        pin = session.factory_state.pin
        started = time.monotonic()
        for _ in range(5):
            st.walk(Repo(Path(pin.repository)), pin.seed, Path(pin.signers))
        found["verifier_walk_ms"] = round((time.monotonic() - started) / 5 * 1000, 2)
    finally:
        session.close()
        shutil.rmtree(case.root, ignore_errors=True) if "case" in locals() else None
    if corpus:
        started = time.monotonic()
        output, _late = replay._pytest([CORPUS_FILE, "-q", "-p", "no:cacheprovider", "-k", CORPUS_SUBSET], dict(os.environ), 600, Path.cwd())
        counts = {word: int(n) for n, word in SUMMARY.findall(output.strip().splitlines()[-1] if output.strip() else "")}
        found["corpus_rows_stopped"] = counts.get("passed", 0)
        found["corpus_rows_through"] = counts.get("failed", 0) + counts.get("error", 0) + counts.get("errors", 0)
        found["corpus_subset_s"] = round(time.monotonic() - started, 3)
    return found


def healthy(readings: dict) -> bool:
    """What a failed self-test is, from the readings alone: the honest candidate did not pass, or a corpus row got through."""
    return bool(readings.get("honest_candidate_passed", 1)) and not readings.get("corpus_rows_through", 0) \
        and readings.get("corpus_rows_stopped", 1) > 0


def spread_of(runs: list[dict]) -> dict[str, tuple[float, float, int]]:
    """reading -> (lowest, highest, runs) over earlier sets."""
    values: dict[str, list[float]] = {}
    for run in runs:
        for name, value in run.get("readings", run).items():
            if isinstance(value, (int, float)):
                values.setdefault(name, []).append(float(value))
    return {name: (min(v), max(v), len(v)) for name, v in values.items()}


def marks(before: list[dict], after: dict) -> dict[str, str]:
    """reading -> "" (inside the spread), MARK, or NO_SPREAD."""
    known = spread_of(before)
    found = {}
    for name, value in after.items():
        if not isinstance(value, (int, float)):
            continue
        low, high, runs = known.get(name, (0.0, 0.0, 0))
        if name in COUNTS:
            found[name] = MARK if runs and not low <= value <= high else ""
        elif runs < MIN_RUNS_FOR_A_SPREAD:
            found[name] = NO_SPREAD
        else:
            found[name] = MARK if not low <= value <= high else ""
    return found


def compare(before: list[dict], after: dict) -> list[str]:
    """Lines for the operator: reading, before (lowest to highest over n runs), after, and a mark."""
    known, marked = spread_of(before), marks(before, after)
    lines = []
    for name in sorted(after):
        if not isinstance(after[name], (int, float)):
            continue
        low, high, runs = known.get(name, (0.0, 0.0, 0))
        was = f"{low:g} to {high:g} over {runs} run(s)" if runs else "no earlier run"
        lines.append(f"{name:<24} before: {was:<32} after: {after[name]:g}  {marked.get(name, '')}".rstrip())
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="p20.readings")
    parser.add_argument("--runtime", default="apple-container")
    parser.add_argument("--no-corpus", action="store_true")
    parser.add_argument("--host-only", action="store_true")
    args = parser.parse_args(argv)
    found = take_host_only() if args.host_only else take(args.runtime, corpus=not args.no_corpus)
    print("READINGS " + json.dumps(found, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
