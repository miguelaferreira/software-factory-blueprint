"""G1 static: format, lint and types, plus the suppression budget.

The tools run in a gate cell (no network, tree read-only) with their configuration taken from the
gate store only; a configuration file in the repository under change is never read. Every source
file is named on the command line, so no exclude rule can leave one unchecked. A tool that does not
finish, or a cell that gives no result, fails the gate.

The suppression budget counts the markers a patch adds (`noqa`, `type: ignore`, skip decorators and
the like, from the policy), line by line against the base: one more than the budget fails the gate,
before any tool runs.

A finding the change's base has as well does not fail the change (0162). Findings are counted by file, code and message on
both sides, and a change fails when any count is higher than on its base. Of a finding with a measured value ("26 > 10") the
values are compared: a change may make it smaller, never larger (0173).
"""

from __future__ import annotations

import difflib
import json
import re
import secrets
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from adapters.sandbox.interface import Mount, SandboxRuntime
from adapters.static_analysis.interface import StaticAnalyzer
from p14 import gatecell
from p14.gitutil import Entry, Scratch
from p14.policy import Policy
from p14.results import FAIL, MISSING, PASS, Finding, GateResult, Keys

GATE = "G1"
MAX_STEP_OUTPUT = 2 << 20  # a large code base prints hundreds of findings, and a cut list cannot be compared (0162)
OUTPUT_TRUNCATED, TOOL_TIMEOUT, TOOL_FAILED = "output-truncated", "tool-timeout", "-failed"
BASE_NOT_JUDGED = "base-findings-not-judged"
OTHER_LINE = re.compile(r"\bline \d+")  # "already defined on line 12" moves with every edit above it
MEASURED = re.compile(r"\((\d+) > (\d+)\)")  # "`run` is too complex (26 > 10)": how bad it is, against the limit

RawFinding = tuple[str, str, str]  # code, location, message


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


def place(location: str) -> str:
    """The file of a location, without its line."""
    path, colon, line = location.rpartition(":")
    return path if colon and line.isdigit() else location


def no_result(finding: RawFinding) -> bool:
    """A tool that timed out, stopped early or whose output was cut: not a finding about the code."""
    return finding[0] in (OUTPUT_TRUNCATED, TOOL_TIMEOUT) or finding[0].endswith(TOOL_FAILED)


@dataclass(frozen=True)
class BaseSide:
    """What G1 compares a change with: the base's source files, and the tools' findings on them, run when first needed."""

    files: frozenset[str]
    findings: Callable[[], list[RawFinding]]


def new_findings(found: list[RawFinding], base: list[RawFinding], base_files: frozenset[str],
                 added: dict[str, set[int]]) -> list[RawFinding]:
    """The findings of a change beyond its base's, count by count (0162). When a count has grown, the ones on lines the
    change added are named: which of several equal findings is the new one, nothing can say for certain. Each finding of
    the base excuses one that measures no more than it does (0173)."""
    def key(finding: RawFinding) -> RawFinding:
        return place(finding[1]), finding[0], MEASURED.sub(r"(N > \2)", OTHER_LINE.sub("line N", finding[2]))

    def measure(finding: RawFinding) -> int:
        value = MEASURED.search(finding[2])
        return int(value[1]) if value else 0

    def on_added_line(finding: RawFinding) -> bool:
        path, _, line = finding[1].rpartition(":")
        return line.isdigit() and int(line) in added.get(path, set())

    had: dict[RawFinding, list[int]] = defaultdict(list)
    for finding in base:
        if not no_result(finding):
            had[key(finding)].append(measure(finding))
    groups: dict[RawFinding, list[RawFinding]] = defaultdict(list)
    for finding in found:
        groups[key(finding)].append(finding)
    result = []
    for name, group in groups.items():
        excuses = [] if no_result(group[0]) or name[0] not in base_files else sorted(had.get(name, []))
        for finding in sorted(group, key=lambda f: (-measure(f), on_added_line(f))):
            if excuses and excuses[-1] >= measure(finding):
                excuses.pop()  # the worst of the base for the worst of the change
            else:
                result.append(finding)
    return result


def run_tools(runtime: SandboxRuntime, image: str, analyzer: StaticAnalyzer, policy: Policy, files: list[str], work: Path,
              store: Path, mounts: list[Mount]) -> tuple[gatecell.CellRun, list[RawFinding]]:
    cell_policy = policy.data["gate_cell"]
    steps = [step | {"env": analyzer.env(), "max_output": MAX_STEP_OUTPUT} for step in analyzer.steps(files, cell_policy["g1_timeout_s"])]
    run = gatecell.run_job(runtime, image, {"steps": steps}, gate=GATE,
                           mounts=[gatecell.work_mount(work), Mount(str(store), gatecell.STORE_TARGET), *mounts],
                           timeout_s=cell_policy["g1_timeout_s"] * 3 + cell_policy["start_timeout_s"],
                           cpus=cell_policy["cpus"], memory=cell_policy["memory"])
    found: list[RawFinding] = []
    for step in run.steps:
        found += analyzer.findings(step)
        if step.get("output_truncated"):
            found.append((OUTPUT_TRUNCATED, step["name"], f"{step['name']} printed more than {MAX_STEP_OUTPUT} bytes"))
    return run, found


def base_findings(runtime: SandboxRuntime, image: str, analyzer: StaticAnalyzer, policy: Policy, files: list[str], work: Path,
                  store: Path, mounts: list[Mount], cache: Path) -> list[RawFinding]:
    """The tools' findings on a base tree exported to `work`. Kept in `cache`, whose name the caller makes from the base
    tree, the gate set and the environment. A run that gave no result is not kept and raises."""
    if cache.is_file():
        return [tuple(f) for f in json.loads(cache.read_text())]
    run, found = run_tools(runtime, image, analyzer, policy, files, work, store, mounts)
    failed = run.error or next((f"{code}: {message}" for code, _l, message in found if no_result((code, _l, message))), "")
    if failed:
        raise BaseNotJudged(failed[:300])
    cache.parent.mkdir(parents=True, exist_ok=True)
    whole = cache.with_name(f"{cache.name}.{secrets.token_hex(4)}")
    whole.write_text(json.dumps(found))
    whole.replace(cache)
    return found


class BaseNotJudged(RuntimeError):
    """The tools gave no complete result on the base, so there is nothing to compare a change with."""


def check(runtime: SandboxRuntime, image: str, analyzer: StaticAnalyzer, policy: Policy, scratch: Scratch,
          entries: list[Entry], tree: str, work: Path, store: Path, keys: Keys, mounts: list[Mount] | None = None,
          base: BaseSide | None = None) -> GateResult:
    """`mounts` are the tool environment and the repository's own (0044), read-only. Without `base` every finding counts."""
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
        run, raw = run_tools(runtime, image, analyzer, policy, files, work, store, mounts or [])
        details |= {"cell_start_s": round(run.started_s, 3), "cell_wall_s": round(run.wall_s, 3), "files": len(files),
                    "findings_in_tree": len(raw)}
        if run.error:
            found.append(Finding(GATE, "gate-cell-failed", "gate cell", run.error))
            result = MISSING
        elif raw and base is not None:
            try:
                before = base.findings()
            except BaseNotJudged as exc:
                found.append(Finding(GATE, BASE_NOT_JUDGED, "base", str(exc)))
                result = MISSING
                before = []
            details["findings_on_base"] = len(before)
            if result != MISSING:
                raw = new_findings(raw, before, base.files, _added(entries, scratch, analyzer))
        if result != MISSING:
            found += [Finding(GATE, code, location, message[:200]) for code, location, message in raw]
        if found and result == PASS:
            result = FAIL
    return GateResult(GATE, result, keys, found, details, round(time.monotonic() - started, 4))


def _added(entries: list[Entry], scratch: Scratch, analyzer: StaticAnalyzer) -> dict[str, set[int]]:
    return {path: {n for n, _t in added_lines(scratch.blob(e.old_sha).decode("utf-8", "replace"), scratch.blob(e.new_sha).decode("utf-8", "replace"))}
            for e in entries if e.status != "D" and analyzer.is_source(path := e.path.decode("utf-8", "replace"))}
