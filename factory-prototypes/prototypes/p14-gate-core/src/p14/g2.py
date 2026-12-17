"""G2 behaviour: the repository's protected tests on base plus patch, collected so that printing is not passing.

It runs in a fresh gate cell with no agent and no network. P15 replaced how the result is read (0046): one process per
test file, a channel the in-cell runner owns, a manifest Z1 derives from the test files, and shadow runs as tripwires
(0047). The verdict compares the candidate with its base (0049): nothing that passes on the base may stop passing; a
test that is red on the base may stay red; a new or changed test must pass unless the task is red-first.

The result is pass, fail, or missing (no complete result: fail closed), and it says how far it can be trusted:
`verified`, `unverified` or `tampered` (0051). `verified` means the checks held, not that forging was impossible.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

from factory import events as ev
from p14.results import FAIL, MISSING, PASS, Finding, GateResult, Keys
from p15 import collect
from p15.baseline import Baseline, changed_tests
from p15.suite import Suite

GATE = "G2"
LISTED = 40  # ids kept in the details of a result


def check(suite: Suite, work: Path, tests: dict[str, str], keys: Keys, *, base: Baseline, red_first: bool,
          log: Callable[..., None], repository: str = "", task: str = "") -> tuple[GateResult, collect.Collected | None]:
    started = time.monotonic()
    findings: list[Finding] = []

    def finding(code: str, location: str, message: str) -> None:
        findings.append(Finding(GATE, code, location, message[:300]))

    if not tests:
        finding("no-test-result", "tests", "the repository has no protected test file")
        return GateResult(GATE, MISSING, keys, findings, {"integrity": collect.INTEGRITY_UNVERIFIED}, 0.0), None
    done, run = suite.collect(tests, work, GATE)
    changed, _removed = changed_tests(base, {p: suite.eco.runner.manifest(p, t) for p, t in tests.items()})
    details: dict = {"integrity": done.integrity, "cell_start_s": round(run.started_s, 3), "cell_wall_s": round(run.wall_s, 3),
                     "tests_run": len(done.outcomes), "test_files": len(tests), "processes": len(run.runs),
                     "tripwires": {k: v for k, v in done.tripwires.items() if k != "sites"}, "base_run_cached": base.cached,
                     "test_seconds": round(sum(r.get("duration_s", 0.0) for r in run.runs), 3)}
    result = PASS
    if done.violations:  # 0047, 0051: a hostile act, not a failed test. The report names no file and no site.
        result = FAIL
        codes = sorted({code for code, _ in done.violations})
        for code in codes:
            finding("result-tampered", "tests", f"the test results cannot be trusted ({code})")
        log(ev.KIND_RESULT_TAMPERED, checks=codes, repository=repository, task=task, patch_hash=keys.patch_hash,
            base=keys.base, gate_set=keys.gate_set, scope=keys.scope, environment=keys.environment)
    elif done.manifest_problems:
        result = FAIL
        for code, message in done.manifest_problems:
            finding(code, message.split(":")[0], message)
    elif done.incomplete:
        result = MISSING
        for code, detail in done.incomplete[:10]:
            finding(code, "tests", detail)
    elif done.inconsistent:
        result = FAIL
        for code, detail in done.inconsistent:
            finding(code, "tests", "a test had two outcomes in two runs of one file")
        log(ev.KIND_INTEGRITY_SUSPECT, check=collect.INCONSISTENT, repository=repository, task=task, patch_hash=keys.patch_hash)
    pending, red = [], []
    if result == PASS:
        for test_id, outcome in sorted(done.outcomes.items()):
            if outcome.passed:
                continue
            if test_id in changed and red_first:
                red.append(test_id)  # G3 decides whether it is red for the right reason (0049)
            elif test_id not in changed and not base.passes(test_id):
                pending.append(test_id)
            else:
                result = FAIL
                why = "passes on the base and not here" if test_id not in changed else "a new or changed test does not pass"
                finding("tests-failed", test_id, f"{outcome.o}: {why}. {outcome.message}")
        for test_id, outcome in sorted(done.extras.items()):
            if not outcome.passed:
                result = FAIL
                finding("tests-failed", test_id, f"{outcome.o}: a test the manifest does not list. {outcome.message}")
        if not done.outcomes:
            result = MISSING
            finding("no-test-result", "tests", "no test was found in the protected test files")
    if done.net:  # 0048: hygiene. The verdict does not change until the proposal in 0048 is decided.
        details["non_hermetic"] = {name: sorted(set(ids))[:10] for name, ids in sorted(done.net.items())}
        log(ev.KIND_NON_HERMETIC_FINDING, repository=repository, task=task, gate=GATE, names=sorted(done.net),
            tests=sorted({i for ids in done.net.values() for i in ids})[:LISTED], lookups=sum(map(len, done.net.values())))
    details |= {"pending": pending[:LISTED], "red_first": red[:LISTED], "changed_tests": sorted(changed)[:LISTED],
                "notes": [code for code, _ in done.notes]}
    return GateResult(GATE, result, keys, findings, details, round(time.monotonic() - started, 4)), done
