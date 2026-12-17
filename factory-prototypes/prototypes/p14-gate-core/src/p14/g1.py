"""G1 static: format, lint and types, plus the suppression budget.

The tools run in a gate cell (no network, tree read-only) with their configuration taken from the
gate store only; a configuration file in the repository under change is never read. Every source
file is named on the command line, so no exclude rule can leave one unchecked. A tool that does not
finish, or a cell that gives no result, fails the gate.

The suppression budget counts the markers a patch adds (`noqa`, `type: ignore`, skip decorators and
the like, from the policy), line by line against the base: one more than the budget fails the gate,
before any tool runs.
"""

from __future__ import annotations

import difflib
import re
import time
from pathlib import Path

from adapters.sandbox.interface import Mount, SandboxRuntime
from adapters.static_analysis.interface import StaticAnalyzer
from p14 import gatecell
from p14.gitutil import Entry, Scratch
from p14.policy import Policy
from p14.results import FAIL, MISSING, PASS, Finding, GateResult, Keys

GATE = "G1"


def added_lines(old: str, new: str) -> list[tuple[int, str]]:
    before, after = old.splitlines(), new.splitlines()
    matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
    return [(j + 1, after[j]) for tag, _i1, _i2, j1, j2 in matcher.get_opcodes() if tag in ("insert", "replace")
            for j in range(j1, j2)]


def count_suppressions(entries: list[Entry], scratch: Scratch, analyzer: StaticAnalyzer,
                       policy: Policy) -> list[Finding]:
    patterns = [re.compile(p, re.IGNORECASE) for p in policy.data["suppressions"]["markers"]]
    found = []
    for entry in entries:
        location = entry.path.decode("utf-8", "replace")
        if entry.status == "D" or not analyzer.is_source(location):
            continue
        old = scratch.blob(entry.old_sha).decode("utf-8", "replace")
        new = scratch.blob(entry.new_sha).decode("utf-8", "replace")
        for number, text in added_lines(old, new):
            if any(p.search(text) for p in patterns):
                found.append(Finding(GATE, "suppression-marker", f"{location}:{number}", text.strip()[:120]))
    return found


def check(runtime: SandboxRuntime, image: str, analyzer: StaticAnalyzer, policy: Policy, scratch: Scratch,
          entries: list[Entry], tree: str, work: Path, store: Path, keys: Keys, mounts: list[Mount] | None = None) -> GateResult:
    """`mounts` are the tool environment and the repository's own (0044), read-only."""
    started = time.monotonic()
    budget = policy.data["suppressions"]["budget"]
    markers = count_suppressions(entries, scratch, analyzer, policy)
    details: dict = {"suppressions_added": len(markers), "suppression_budget": budget, "tools": analyzer.tool_versions()}
    found = markers[budget:] if len(markers) > budget else []
    result = FAIL if found else PASS
    changed_source = any(analyzer.is_source(e.path.decode("utf-8", "replace")) for e in entries)
    details["tools_ran"] = changed_source and not found
    if changed_source and not found:
        files = sorted(p.decode() for p in scratch.paths(tree) if analyzer.is_source(p.decode("utf-8", "replace")))
        cell_policy = policy.data["gate_cell"]
        steps = [step | {"env": analyzer.env()} for step in analyzer.steps(files, cell_policy["g1_timeout_s"])]
        run = gatecell.run_job(runtime, image, {"steps": steps}, gate=GATE,
                               mounts=[gatecell.work_mount(work), Mount(str(store), gatecell.STORE_TARGET), *(mounts or [])],
                               timeout_s=cell_policy["g1_timeout_s"] * 3 + cell_policy["start_timeout_s"],
                               cpus=cell_policy["cpus"], memory=cell_policy["memory"])
        details |= {"cell_start_s": round(run.started_s, 3), "cell_wall_s": round(run.wall_s, 3), "files": len(files)}
        if run.error:
            found.append(Finding(GATE, "gate-cell-failed", "gate cell", run.error))
            result = MISSING
        for step in run.steps:
            found += [Finding(GATE, code, location, message[:200]) for code, location, message in analyzer.findings(step)]
        if found and result == PASS:
            result = FAIL
    return GateResult(GATE, result, keys, found, details, round(time.monotonic() - started, 4))
