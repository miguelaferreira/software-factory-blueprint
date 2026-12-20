"""G2 behaviour: the repository's protected tests on base plus patch, collected so that printing is not passing.

It runs in a fresh gate cell with no agent and no network. P15 replaced how the result is read (0046): one process per
test file, a channel the in-cell runner owns, a manifest Z1 derives from the test files, and shadow runs as tripwires
(0047). The verdict compares the candidate with its base (0049): nothing that passes on the base may stop passing; a
test that is red on the base may stay red; a new or changed test must pass unless the task is red-first.

The tests the change must turn green are always shadowed (0053). A test that tries to reach the network fails G2
unless the gate store excuses it with an entry that has not expired (0057).

The result is pass, fail, or missing (no complete result: fail closed), and it says how far it can be trusted:
`verified`, `unverified` or `tampered` (0051). `verified` means the checks held, not that forging was impossible.
"""

from __future__ import annotations

import re
import time
from datetime import date
from pathlib import Path
from typing import Callable

from adapters.test_runner.interface import ID_SEPARATOR
from factory import events as ev
from p14.results import FAIL, MISSING, PASS, Finding, GateResult, Keys
from p15 import collect
from p15.baseline import BASE_COVERAGE_FAILED, BaseCoverageFailed, Baseline, changed_tests, own_changes, regression_files
from p15.suite import Suite

GATE = "G2"
LISTED = 40  # ids kept in the details of a result
NON_HERMETIC = "non-hermetic-test"
EXCEPTIONS_INVALID = "network-exceptions-invalid"
EXCEPTION_FIELDS = ("test", "owner", "reason", "expires")
REGRESSION_FILE_CAP = 10  # 0060 point 4


def regression_targets(base: Baseline, ids: list[str], touched: dict[str, set[int]]) -> tuple[dict[str, set[str]], tuple[str, ...], dict]:
    """(targets, files past the cap to draw first, what was found) for the tests a change could break (0060): every test
    passing on the base in a test file whose base run executed a line the patch changes or deletes."""
    files = regression_files(base, touched)
    kept, past = files[:REGRESSION_FILE_CAP], files[REGRESSION_FILE_CAP:]
    by_file: dict[str, set[str]] = {}
    for test_id in ids:
        path, local = test_id.split(ID_SEPARATOR, 1)
        if base.passes(test_id) and any(path == f for f, _ in kept):
            by_file.setdefault(path, set()).add(local)
    return by_file, tuple(f for f, _ in past), {"files": len(files), "targeted_files": len(kept), "past_cap": len(past)}


def targets_of(base: Baseline, ids: list[str], changed: set[str], tests_from: tuple[str, ...]) -> dict[str, set[str]]:
    """The tests the change must turn green, by file (0053): new or changed, not passing on the base, or recorded for
    `tests_from`."""
    aimed = {i for i in ids if i in changed or not base.passes(i)} | set(tests_from).intersection(ids)
    found: dict[str, set[str]] = {}
    for test_id in aimed:
        path, local = test_id.split(ID_SEPARATOR, 1)
        found.setdefault(path, set()).add(local)
    return found


EXPIRES_FORM = re.compile(r"\d{4}-\d{2}-\d{2}")


def network_exceptions(entries: list[dict], base: Baseline, today: date) -> tuple[dict[str, dict], list[str]]:
    """(the entries that excuse a test today, by test id; the problems that make the list invalid) (0057). Entries are
    checked against the base's tests, so a candidate that deletes an excused test is not refused for it."""
    active, problems = {}, []
    for number, entry in enumerate(entries):
        missing = [k for k in EXCEPTION_FIELDS if not isinstance(entry.get(k), str) or not entry[k].strip()]
        if missing:
            problems.append(f"entry {number}: no {', '.join(missing)}")
            continue
        try:  # 0105 point 1: one form only. `fromisoformat` alone also reads 20261220 and 2026-W52-7, which the differ cannot order
            if not EXPIRES_FORM.fullmatch(entry["expires"]):
                raise ValueError(entry["expires"])
            expires = date.fromisoformat(entry["expires"])
        except ValueError:
            problems.append(f"entry {number}: expires is not a date in the form YYYY-MM-DD: {entry['expires'][:20]}")
            continue
        if entry["test"] not in base.outcomes:
            problems.append(f"entry {number}: no test {entry['test'][:120]} on the base")
            continue
        if today <= expires:
            active[entry["test"]] = entry
    return active, problems


def check(suite: Suite, work: Path, tests: dict[str, str], keys: Keys, *, base: Baseline, red_first: bool,
          log: Callable[..., None], repository: str = "", task: str = "", tests_from: tuple[str, ...] = (),
          exceptions: list[dict] | None = None, today: date | None = None, targeting: bool = True,
          touched: dict[str, set[int]] | None = None,
          base_coverage: Callable[[], Baseline] | None = None) -> tuple[GateResult, collect.Collected | None]:
    started = time.monotonic()
    findings: list[Finding] = []

    def finding(code: str, location: str, message: str) -> None:
        findings.append(Finding(GATE, code, location, message[:300]))

    if not tests:
        finding("no-test-result", "tests", "the repository has no protected test file")
        return GateResult(GATE, MISSING, keys, findings, {"integrity": collect.INTEGRITY_UNVERIFIED}, 0.0), None
    excused, problems = network_exceptions(exceptions or [], base, today or date.today())
    if problems:  # an operator's list that does not hold: no result until it is fixed (0057)
        for problem in problems[:10]:
            finding(EXCEPTIONS_INVALID, "gate store", problem)
        return GateResult(GATE, MISSING, keys, findings, {"integrity": collect.INTEGRITY_UNVERIFIED}, 0.0), None
    manifests = {p: suite.eco.runner.manifest(p, t) for p, t in tests.items()}
    changed, _removed = changed_tests(base, manifests)  # what the targets cover (0053): own text or the rest of the file
    own = own_changes(base, manifests)  # what the verdict treats as new or changed (0059)
    ids = [f"{m.path}{ID_SEPARATOR}{local}" for m in manifests.values() for local in m.ids]
    targets = targets_of(base, ids, changed, tests_from) if targeting else {}
    optional, prefer, regression = {}, (), {"files": 0}
    if targeting and touched and base_coverage is not None:
        try:
            optional, prefer, regression = regression_targets(base_coverage(), ids, touched)
        except BaseCoverageFailed as exc:  # 0063: without the base's coverage, no regression tripwires: no result
            finding(BASE_COVERAGE_FAILED, "base", str(exc)[:300])
            return GateResult(GATE, MISSING, keys, findings, {"integrity": collect.INTEGRITY_UNVERIFIED}, 0.0), None
    done, run = suite.collect(tests, work, GATE, targets=targets, optional=optional, prefer=prefer)
    details: dict = {"integrity": done.integrity, "cell_start_s": round(run.started_s, 3), "cell_wall_s": round(run.wall_s, 3),
                     "tests_run": len(done.outcomes), "test_files": len(tests), "processes": len(run.runs),
                     "tripwires": {k: v for k, v in done.tripwires.items() if k != "sites"}, "base_run_cached": base.cached,
                     "test_seconds": round(sum(r.get("duration_s", 0.0) for r in run.runs), 3),
                     "world_seconds": round(sum(r.get("world_s", 0.0) for r in run.runs), 3)}  # 0052's cost, for M2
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
    elif done.no_site:  # 0053: a test the change needs cannot be shadowed, so its pass cannot be verified
        result = FAIL
        for test_id in done.no_site[:10]:
            finding(collect.TARGET_NO_SITE, test_id, "this test must pass for the change and has no expected value the "
                    "gate can change: assert with a literal expected value in the test's own body")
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
            if test_id in own and red_first:
                red.append(test_id)  # G3 decides whether it is red for the right reason (0049)
            elif test_id not in own and not base.passes(test_id):
                pending.append(test_id)
            else:
                result = FAIL
                why = "passes on the base and not here" if test_id not in own else "a new or changed test does not pass"
                finding("tests-failed", test_id, f"{outcome.o}: {why}. {outcome.message}")
        for test_id, outcome in sorted(done.extras.items()):
            if not outcome.passed:
                result = FAIL
                finding("tests-failed", test_id, f"{outcome.o}: a test the manifest does not list. {outcome.message}")
        if not done.outcomes:
            result = MISSING
            finding("no-test-result", "tests", "no test was found in the protected test files")
    if done.net:  # 0048 records it; 0057 decides: a networked test fails G2 unless an unexpired entry excuses it
        details["non_hermetic"] = {name: sorted(set(ids))[:10] for name, ids in sorted(done.net.items())}
        log(ev.KIND_NON_HERMETIC_FINDING, repository=repository, task=task, gate=GATE, names=sorted(done.net),
            tests=sorted({i for ids in done.net.values() for i in ids})[:LISTED], lookups=sum(map(len, done.net.values())))
        reached: dict[str, set[str]] = {}
        for name, test_ids in done.net.items():
            for test_id in test_ids:
                reached.setdefault(test_id, set()).add(name)
        details["network_excused"] = sorted(i for i in reached if i in excused)[:LISTED]
        for test_id, names in sorted(reached.items()):
            if test_id not in excused:
                result = FAIL if result == PASS else result
                finding(NON_HERMETIC, test_id, f"the test tried to reach {', '.join(sorted(names)[:8])}; a protected test "
                        "may not use the network, and the gate store has no current exception for it")
    details |= {"pending": pending[:LISTED], "red_first": red[:LISTED], "changed_tests": sorted(own)[:LISTED], "affected_tests": sorted(changed - own)[:LISTED],
                "notes": [code for code, _ in done.notes], "regression": regression | {"unshadowed": done.unshadowed[:LISTED]},
                "targets": sorted(f"{p}{ID_SEPARATOR}{l}" for p, ls in targets.items()
                                                                                for l in ls)[:LISTED]}
    return GateResult(GATE, result, keys, findings, details, round(time.monotonic() - started, 4)), done
