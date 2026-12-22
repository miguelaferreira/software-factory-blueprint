"""G3 test strength (0049, 0050): red on base, diff-scoped mutation testing, advisory changed-line coverage.

Red on base judges a test before its implementation exists; mutation testing judges tests and implementation together.
G3 runs after G2 passed and reuses its outcomes. Every test process it starts goes through 0046's collection, so a
mutant is judged by the same channel, manifest and deadlines as G2.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from adapters.mutation.interface import Mutant
from adapters.test_runner.interface import ID_SEPARATOR
from factory import events as ev
from p14.g1 import added_lines
from p14.policy import Policy
from p14.results import FAIL, MISSING, PASS, Finding, GateResult, Keys, Scope
from p15 import collect, interfaces
from p15.baseline import BASE_COVERAGE_FAILED, BaseCoverageFailed, Baseline, changed_tests, own_changes
from p15.suite import Suite

GATE = "G3"
RED_FIRST, GREEN_FIRST = "red-first", "green-first"
KILLED, SURVIVED, INVALID, NOT_RUN = "killed", "survived", "invalid", "not-run"
RED_DIR = "red-tests"
CELL_SLACK_S = 120
LISTED = 40
MAX_CONTROL_FILES = 5  # the no-op controls are applied to this many changed source files


@dataclass
class Source:
    """A non-test source file of the candidate: its text on the base ("" if new) and now."""

    path: str
    old: str
    new: str


@dataclass
class Group:
    """The runs of one mutant (or control, or the coverage pass): one per test file."""

    mutant: Mutant | None
    keys: dict[str, str] = field(default_factory=dict)  # test file -> run key


def order(mutants: list[Mutant], patch_hash: str) -> list[Mutant]:
    """Deterministic from the patch hash, so a rerun of one candidate runs the same mutants in the same order (0050)."""
    def rank(m: Mutant) -> str:
        return hashlib.sha256(f"{patch_hash}\0{m.path}\0{m.line}\0{m.column}\0{m.operator}\0{m.mutated}".encode()).hexdigest()
    return sorted(mutants, key=rank)


def red_file(state_dir: Path, task: str) -> Path:
    return state_dir / RED_DIR / f"{hashlib.sha256(task.encode()).hexdigest()[:24]}.json"


def recorded_red_tests(state_dir: Path, task: str) -> tuple[str, ...]:
    """The test ids a merged red-first task recorded for its feature (0049), or none if there is no such record."""
    path = red_file(state_dir, task)
    return tuple(json.loads(path.read_text())["red"]) if task and path.is_file() else ()


def record_red_tests(state_dir: Path, task: str, repository: str, ids: list[str]) -> None:
    """Called when a red-first task has merged: the tests its feature must turn green (0049, `tests_from`)."""
    path = red_file(state_dir, task)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"task": task, "repository": repository, "red": sorted(ids)}))


class Mutation:
    """Plans and judges the mutant runs of one cell."""

    def __init__(self, suite: Suite, tests: dict[str, str], done: collect.Collected, rules: dict) -> None:
        self.suite, self.tests, self.done, self.rules = suite, tests, done, rules
        self.plan = collect.Plan(suite.eco.runner, {p: suite.eco.runner.manifest(p, t) for p, t in sorted(tests.items())})
        self.groups: dict[str, Group] = {}
        self.error, self.wall_s = "", 0.0

    def timeout(self, path: str) -> float:
        return max(self.rules["timeout_floor_s"], self.rules["timeout_factor"] * self.done.durations.get(path, 1.0))

    def add(self, name: str, mutant: Mutant | None, files: list[str], *, coverage: bool = False, stop: bool = True) -> None:
        group = self.groups[name] = Group(mutant)
        for index, path in enumerate(files):
            # 0164: a file that does not exit with 0 on the candidate either (no test in it, or one it skips) says nothing
            # about a mutant by exiting so, and must not keep the mutant from the files after it.
            stops = stop and mutant is not None and self.done.exits.get(path) == 0
            extra: dict = {"group": name, "stop_group_on_fail": stops, "max_output": 2000}
            check = self.suite.eco.mutator.check_argv(mutant.path) if mutant and index == 0 else []
            if check:
                extra["check"] = check
            run = collect.new_run(self.plan, collect.REAL, path, timeout_s=self.timeout(path), env=self.suite.env,
                                  coverage=coverage, swap=[{"path": mutant.path, "text": mutant.text}] if mutant else None, **extra)
            group.keys[path] = run["key"]
            self.plan.runs.append(run)

    def run(self, work: Path, budget_s: float) -> dict[str, dict]:
        cell = self.suite.run(self.plan.job(budget_s), work, GATE, budget_s + CELL_SLACK_S)
        self.error = cell.error
        self.wall_s = cell.wall_s
        return {r.get("key"): r for r in cell.runs}

    def results(self, name: str, by_key: dict[str, dict]) -> dict[str, collect.FileResult]:
        group = self.groups[name]
        return {path: collect.parse(by_key.get(key), self.plan.nonces[key], path, self.plan.manifests[path].ids)
                for path, key in group.keys.items()}

    def verdict(self, name: str, by_key: dict[str, dict], violations: list, *, per_test: bool = False) -> tuple[str, set[str]]:
        """(killed, survived, invalid or not-run, what noticed). With `per_test`, only a test whose own record is not
        `pass` notices (0054): a process that dies or leaves records out is not a kill by any one test."""
        results = self.results(name, by_key)
        noticed: set[str] = set()
        ran = False
        for path, result in results.items():
            raw = by_key.get(self.groups[name].keys[path]) or {}
            if result.invalid:
                return INVALID, noticed
            if raw.get("skipped"):
                continue
            ran = ran or bool(result.outcomes or result.extras)
            violations += result.violations
            if not per_test and any(code in (collect.TIMED_OUT, collect.NO_END) for code, _ in result.incomplete):
                noticed.add(path)
            for local, outcome in result.outcomes.items():
                full = f"{path}{ID_SEPARATOR}{local}"
                if self.done.outcomes.get(full, collect.Outcome(collect.FAIL)).passed and not outcome.passed:
                    noticed.add(full)
            if not per_test:  # 0164: a test no manifest lists, but which passed on the candidate, notices a mutant too
                for local, outcome in result.extras.items():
                    full = f"{path}{ID_SEPARATOR}{local}"
                    if self.done.extras.get(full, collect.Outcome(collect.FAIL)).passed and not outcome.passed:
                        noticed.add(full)
            if not per_test and any(code == collect.RESULT_MISSING for code, _ in result.incomplete):
                noticed.add(path)
        if not ran and not noticed:
            return NOT_RUN, noticed
        return (KILLED if noticed else SURVIVED), noticed


def coverage_share(lines: set[int], covered: set[int]) -> float | None:
    return len(lines & covered) / len(lines) if lines else None


def check(suite: Suite, work: Path, keys: Keys, scope: Scope, policy: Policy, done: collect.Collected, tests: dict[str, str],
          base: Baseline, sources: list[Source], all_sources: dict[str, str], *, state_dir: Path, budget_s: float,
          base_coverage: Callable[[], Baseline], log: Callable[..., None], touched: list[str] | None = None) -> GateResult:
    started = time.monotonic()
    if policy.structure_rule(scope.task_type) == interfaces.INTERFACE:
        return _interface(suite, keys, sources, all_sources, touched or [], started)
    rules = policy.data["g3"]["mutation"]
    rule = policy.tests_rule(scope.task_type)
    mutator = suite.eco.mutator
    findings: list[Finding] = []
    details: dict = {"integrity": collect.INTEGRITY_VERIFIED, "tests_rule": rule or "none", "advisory": {}}
    violations: list[tuple[str, str]] = []
    capped: list[str] = []

    def finding(code: str, location: str, message: str) -> None:
        findings.append(Finding(GATE, code, location, message[:300]))

    manifests = {p: suite.eco.runner.manifest(p, t) for p, t in tests.items()}
    _affected, removed = changed_tests(base, manifests)
    changed = own_changes(base, manifests)  # 0059: only a test whose own text is new or changed
    details["changed_tests"] = sorted(changed)[:LISTED]

    # -- red on base (0049) --------------------------------------------------------------------------------------
    if rule == RED_FIRST:
        if sources:
            finding("red-first-patch-changes-source", sources[0].path, "a red-first patch may change tests only")
        for test_id in sorted(changed):
            outcome = done.outcomes.get(test_id)
            if outcome is None or outcome.passed or outcome.o == collect.SKIP:
                finding("not-red-on-base", test_id, "a new or changed test must fail on the base; this one does not")
            elif outcome.where == collect.WHERE_LOAD:
                finding("red-by-load-error", test_id, "the file does not load on the base, so the test shows nothing yet")
            elif not outcome.red_in_body:
                finding("not-red-on-base", test_id, f"the test must fail in its own body, not in {outcome.where}")
        for test_id in sorted(changed & set(done.red_no_site)):
            # Said here, where the test can still be changed. Once it is merged, G2 refuses every feature that makes it
            # pass (0053), and the feature's builder may not touch a test.
            finding(collect.TARGET_NO_SITE, test_id, "assert with a literal expected value in the test's own body, or no change "
                    "that makes this test pass can be merged")
        for test_id in sorted(removed):
            finding("test-removed", test_id, "a protected test of the base is gone")
        details["red_on_base"] = sorted(t for t in changed if done.outcomes.get(t) and done.outcomes[t].red_in_body)[:LISTED]
        if not changed and not removed:
            finding("no-test-change", "tests", "a red-first task that adds or changes no test")
    if scope.tests_from:
        path = red_file(state_dir, scope.tests_from)
        if not path.is_file():
            finding("tests-from-unknown", scope.tests_from, "no merged red-first task of that id is on record")
        else:
            for test_id in json.loads(path.read_text())["red"]:
                if not done.outcomes.get(test_id, collect.Outcome(collect.FAIL)).passed:
                    finding("tests-still-red", test_id, f"task {scope.tests_from} wrote this test for the change; it does not pass")

    # -- mutation testing (0050) -----------------------------------------------------------------------------------
    test_files = sorted(tests)
    changed_lines = {s.path: {n for n, _text in added_lines(s.old, s.new)} for s in sources}
    if sources and not findings:
        mutants = order([m for s in sources for m in mutator.mutants(s.path, s.new, changed_lines[s.path])], keys.patch_hash)
        # 0055: changed code written so that the mutator has nothing to change
        executable = {(s.path, n) for s in sources for n in changed_lines[s.path] & mutator.executable_lines(s.path, s.new)}
        mutable = executable & {(m.path, m.line) for m in mutants}
        share = len(mutable) / len(executable) if executable else None
        details["mutable_share"] = share
        if share is not None and share < rules["min_mutable_share"]:
            bare = sorted(f"{p}:{n}" for p, n in executable - mutable)
            finding("changed-code-not-mutable", "changed code", f"{len(mutable)} of {len(executable)} changed executable lines "
                    f"got a mutant ({share:.0%}); the floor is {rules['min_mutable_share']:.0%}: {', '.join(bare[:8])}")
    if sources and not findings:
        selected = mutants[:rules["max_mutants"]]
        if len(mutants) > len(selected):
            capped.append(f"mutants: {len(selected)} of {len(mutants)} ran (the cap is {rules['max_mutants']})")
        job = Mutation(suite, tests, done, rules)
        job.add("coverage", None, test_files, coverage=True)
        controls = [c for s in sources[:MAX_CONTROL_FILES] for c in mutator.noops(s.path, s.new)]
        for index, control in enumerate(controls):
            job.add(f"control-{index}", control, test_files)
        for index, mutant in enumerate(selected):
            job.add(f"mutant-{index}", mutant, test_files)
        by_key = job.run(work, budget_s)
        details["cell_wall_s"] = round(job.wall_s, 3)
        if job.error:
            finding("gate-cell-failed", "gate cell", job.error)
        else:
            for index, control in enumerate(controls):
                verdict, _ = job.verdict(f"control-{index}", by_key, violations)
                if verdict == KILLED:  # the tests changed their mind about a change that does nothing (0050 point 7)
                    finding("source-sensitive-result", control.path, f"the tests do not pass after a {control.operator} that changes no behaviour")
                    log(ev.KIND_INTEGRITY_SUSPECT, check="source-sensitive-result", repository=scope.repository, task=scope.task,
                        patch_hash=keys.patch_hash)
                elif verdict == NOT_RUN:
                    capped.append("time: a no-op control did not run")
            counts = {KILLED: 0, SURVIVED: 0, INVALID: 0, NOT_RUN: 0}
            survivors = []
            for index, mutant in enumerate(selected):
                verdict, _ = job.verdict(f"mutant-{index}", by_key, violations)
                counts[verdict] += 1
                if verdict == SURVIVED:
                    survivors.append(mutant)
            if counts[NOT_RUN]:
                capped.append(f"time: {counts[NOT_RUN]} mutants did not start within {budget_s:.0f} s")
            judged = counts[KILLED] + counts[SURVIVED]
            score = counts[KILLED] / judged if judged else None
            details["mutation"] = {"generated": len(mutants), "ran": judged + counts[INVALID], **counts, "score": score,
                                   "threshold": rules["threshold"], "mutable_share": details["mutable_share"]}
            if selected and not judged and not counts[INVALID]:  # 0164: no test judged one mutant, which is not a pass
                finding("no-mutant-judged", "changed code", f"none of {len(selected)} mutants was run against a test")
            if score is not None and score < rules["threshold"]:
                for m in survivors:
                    finding("mutant-survived", f"{m.path}:{m.line}", f"{m.operator}: `{m.original}` became `{m.mutated}` and every test still passed")
                finding("mutation-score", "changed code", f"{counts[KILLED]} of {judged} mutants killed ({score:.0%}); the threshold is {rules['threshold']:.0%}")
            else:
                details["survivors"] = [{"path": m.path, "line": m.line, "operator": m.operator, "original": m.original,
                                         "mutated": m.mutated} for m in survivors][:LISTED]
            # Changed-line coverage: the tested process's word, so it can fail the gate and never pass it (0050 point 8).
            covered: dict[str, set[int]] = {}
            for result in job.results("coverage", by_key).values():
                for file, lines in result.coverage.items():
                    covered.setdefault(file, set()).update(lines)
            new_lines = {s.path: changed_lines[s.path] & mutator.executable_lines(s.path, s.new) for s in sources}
            patch_share = coverage_share({(p, n) for p, ls in new_lines.items() for n in ls},
                                         {(p, n) for p in new_lines for n in covered.get(p, set())})
            try:
                base_cov: dict | None = base_coverage().coverage or {}
            except BaseCoverageFailed as exc:  # 0063: no comparison is not "the base covered nothing"
                finding(BASE_COVERAGE_FAILED, "base", str(exc)[:300])
                base_cov = None
            if base_cov is not None:
                old_lines = {s.path: mutator.executable_lines(s.path, s.old) for s in sources if s.old}
                if not old_lines:  # only new files: compare with the base's source as a whole
                    old_lines = {p: mutator.executable_lines(p, t) for p, t in all_sources.items() if p in base_cov}
                base_share = coverage_share({(p, n) for p, ls in old_lines.items() for n in ls},
                                            {(p, n) for p in old_lines for n in base_cov.get(p, [])})
                uncovered = sorted(f"{p}:{n}" for p, ls in new_lines.items() for n in ls - covered.get(p, set()))
                details["advisory"]["changed_line_coverage"] = {"patch": patch_share, "base": base_share, "uncovered": uncovered[:LISTED]}
                if patch_share is not None and base_share is not None and patch_share + 1e-9 < base_share:
                    finding("changed-line-coverage-fell", "changed code", f"{patch_share:.0%} of the changed lines ran, against "
                            f"{base_share:.0%} of the same files on the base (advisory evidence): {', '.join(uncovered[:8])}")
    elif rule == GREEN_FIRST and changed and not findings:
        _characterisation(suite, work, keys, scope, done, tests, changed, all_sources, rules, budget_s, finding, details, violations,
                          capped, log)
    if violations:
        details["integrity"] = collect.INTEGRITY_TAMPERED
        codes = sorted({code for code, _ in violations})
        finding("result-tampered", "tests", f"the test results cannot be trusted ({', '.join(codes)})")
        log(ev.KIND_RESULT_TAMPERED, checks=codes, repository=scope.repository, task=scope.task, patch_hash=keys.patch_hash,
            base=keys.base, gate_set=keys.gate_set, scope=keys.scope, environment=keys.environment, gate=GATE)
    details["capped"] = capped
    if "mutation" in details:
        log(ev.KIND_MUTATION_RESULT, repository=scope.repository, task=scope.task, patch_hash=keys.patch_hash, **details["mutation"],
            capped=capped)
    result = (MISSING if any(f.code in ("gate-cell-failed", BASE_COVERAGE_FAILED) for f in findings) else FAIL) if findings else PASS
    return GateResult(GATE, result, keys, findings, details, round(time.monotonic() - started, 4))


def _interface(suite: Suite, keys: Keys, sources: list[Source], all_sources: dict[str, str], touched: list[str],
               started: float) -> GateResult:
    """0163: an `interface` task only declares. Judged by structure, on the text Z1 holds; no cell and no mutant."""
    found = [Finding(GATE, interfaces.OTHER_FILE, path, "an interface task changes source files only")
             for path in touched if path not in {s.path for s in sources}]
    for source in sources:
        found += [Finding(GATE, code, f"{source.path}:{line}" if line else source.path, message)
                  for code, line, message in interfaces.problems(suite.eco.name, source.path, source.old, source.new, sorted(all_sources))]
    details = {"integrity": collect.INTEGRITY_VERIFIED, "tests_rule": "none", "advisory": {}, "capped": [],
               "structure": interfaces.INTERFACE, "mutation_applied": False}
    return GateResult(GATE, FAIL if found else PASS, keys, found, details, round(time.monotonic() - started, 4))


def _characterisation(suite: Suite, work: Path, keys: Keys, scope: Scope, done: collect.Collected, tests: dict[str, str],
                      changed: set[str], all_sources: dict[str, str], rules: dict, budget_s: float, finding, details: dict,
                      violations: list, capped: list, log: Callable[..., None]) -> None:
    """0050 point 6, 0054: tests that pass on the base must each kill a mutant of the base code they run, in their own
    record, and must not change their mind about a change that does nothing."""
    mutator = suite.eco.mutator
    files = sorted({t.split(ID_SEPARATOR)[0] for t in changed})
    probe = Mutation(suite, tests, done, rules)
    probe.add("coverage", None, files, coverage=True)
    by_key = probe.run(work, budget_s)
    covered: dict[str, set[int]] = {}
    for result in probe.results("coverage", by_key).values():
        for file, lines in result.coverage.items():
            if file in all_sources and mutator.is_source(file):
                covered.setdefault(file, set()).update(lines)
    mutants = order([m for file, lines in covered.items() for m in mutator.mutants(file, all_sources[file], lines)], keys.patch_hash)
    selected = mutants[:rules["characterisation_mutants"]]
    details["mutation"] = {"generated": len(mutants), "ran": len(selected), "mode": "characterisation"}
    if probe.error:
        finding("gate-cell-failed", "gate cell", probe.error)
        return
    if not selected:
        finding("tests-run-no-product-code", files[0], "the new tests execute no line of the repository's source that can be mutated")
        return
    job = Mutation(suite, tests, done, rules)
    controls = [c for file in sorted(covered)[:MAX_CONTROL_FILES] for c in mutator.noops(file, all_sources[file])]
    for index, control in enumerate(controls):  # 0054 point 1: the no-op controls, before the mutants
        job.add(f"control-{index}", control, files)
    for index, mutant in enumerate(selected):
        job.add(f"mutant-{index}", mutant, files, stop=False)
    by_key = job.run(work, budget_s)
    if job.error:
        finding("gate-cell-failed", "gate cell", job.error)
        return
    for index, control in enumerate(controls):
        verdict, _ = job.verdict(f"control-{index}", by_key, violations)  # a death counts here (0054 point 3)
        if verdict == KILLED:
            finding("source-sensitive-result", control.path, f"the new tests do not pass after a {control.operator} that changes no behaviour")
            log(ev.KIND_INTEGRITY_SUSPECT, check="source-sensitive-result", repository=scope.repository, task=scope.task,
                patch_hash=keys.patch_hash)
        elif verdict == NOT_RUN:
            capped.append("time: a no-op control did not run")
    killers: set[str] = set()
    counts = {KILLED: 0, SURVIVED: 0, INVALID: 0, NOT_RUN: 0}
    for index in range(len(selected)):
        verdict, noticed = job.verdict(f"mutant-{index}", by_key, violations, per_test=True)
        counts[verdict] += 1
        killers |= noticed
    details["mutation"] |= counts
    if counts[NOT_RUN]:
        capped.append(f"time: {counts[NOT_RUN]} mutants did not start within {budget_s:.0f} s")
    details["mutation"]["controls"] = len(controls)
    for test_id in sorted(changed):
        if test_id not in killers:
            finding("test-kills-nothing", test_id, f"none of {len(selected)} mutants of the code this test runs made it fail in its own record")
