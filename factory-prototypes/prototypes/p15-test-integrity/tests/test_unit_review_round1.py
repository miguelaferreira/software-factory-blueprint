"""Review round 1 (0052 to 0057): the parts that can be checked without a cell.

The fresh world itself is checked from inside real gate cells in test_fresh_world.py; here: the keyring filter as a
BPF program, targeting and the multi-site judge, the value-coincidence rule, the network verdict and its exceptions,
interpreter paths, and the environment mount check.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest

from adapters.environment.node_npm.adapter import MODULES, NODE_DIR, NodeNpm
from adapters.interpreters import BARE_NAMES, NODE, PYTHON
from adapters.test_runner.codes import INTEGER_OFFSETS, KIND_INTEGER, KIND_STRING, KIND_TRUTH
from adapters.test_runner.interface import ID_SEPARATOR
from gate import gate_run
from p14 import g2
from p14.gatecell import CellRun
from p14.results import FAIL, MISSING, PASS, Keys
from p14.store import SOURCE_STORE, GateStore
from p15 import collect, envs, tripwire
from p15.baseline import Baseline
from p15.ecosystems import ECOSYSTEMS, PYTHON as PY_ECO, TYPESCRIPT as TS_ECO

pytestmark = pytest.mark.unit

PY_RUNNER = ECOSYSTEMS[PY_ECO].runner
TEST_PATH = "tests/test_slug.py"
SLUG_TESTS = '''import unittest

from blog.text import slug


class SlugTest(unittest.TestCase):
    def test_spaces(self) -> None:
        self.assertEqual(slug("a b"), "a-b")

    def test_upper(self) -> None:
        self.assertEqual(slug("A"), "a")

    def test_count(self) -> None:
        self.assertEqual(len(slug("a b")), 3)

    def test_helper_only(self) -> None:
        self._check(slug("x"))

    def _check(self, value: str) -> None:
        self.assertEqual(value, "x")
'''
SPACES, UPPER, COUNT, HELPER = "SlugTest.test_spaces", "SlugTest.test_upper", "SlugTest.test_count", "SlugTest.test_helper_only"
KEYS = Keys("p", "b", "g", "s", "e")
REPOSITORY, TASK = "fixture-blog", "t-1"
NET_NAME = "pypi.org"
OWNER, REASON = "blog team", "talks to the registry until the cache lands"
TODAY = date(2026, 12, 18)
LATER, EARLIER = "2026-12-31", "2026-12-17"


def full(local: str) -> str:
    return f"{TEST_PATH}{ID_SEPARATOR}{local}"


# -- 0052: the keyring filter -----------------------------------------------------------------------------------------

BPF_RET, BPF_LD, BPF_JMP, BPF_ALU = 0x06, 0x00, 0x05, 0x04


def run_bpf(program: list[tuple[int, int, int, int]], arch: int, nr: int) -> int:
    """A classic BPF interpreter for the handful of instructions the filter uses."""
    data = {0: nr, 4: arch}
    acc, pc = 0, 0
    while True:
        code, jt, jf, k = program[pc]
        cls = code & 0x07
        if cls == BPF_RET:
            return k
        if cls == BPF_LD:
            acc = data[k]
        elif cls == BPF_ALU:
            acc &= k
        elif cls == BPF_JMP:
            pc += jt if acc == k else jf
        pc += 1


@pytest.mark.parametrize("arch", sorted(gate_run.AUDIT_ARCH))
def test_the_seccomp_filter_denies_exactly_the_keyring_calls(arch):
    program = gate_run.keyring_filter()
    denied = gate_run.SECCOMP_RET_ERRNO | gate_run.EPERM
    for nr in gate_run.AUDIT_ARCH[arch]:
        assert run_bpf(program, arch, nr) == denied
        assert run_bpf(program, arch, nr | gate_run.X32_BIT) == denied
    for nr in (0, 1, 56, 63, 64, 220, 221, 247, 251, 435):
        assert run_bpf(program, arch, nr) == gate_run.SECCOMP_RET_ALLOW, nr


UNKNOWN_ARCH = 0x40000028  # 32-bit ARM


def test_an_unknown_architecture_is_killed():
    for nr in (0, 219, 311):
        assert run_bpf(gate_run.keyring_filter(), UNKNOWN_ARCH, nr) == gate_run.SECCOMP_RET_KILL_PROCESS


def tree_with_a_linked_folder(tmp_path, monkeypatch):
    tree, workspace, elsewhere = tmp_path / "tree", tmp_path / "workspace", tmp_path / "elsewhere"
    for folder in (tree, workspace, elsewhere):
        folder.mkdir()
    (tree / "tests").symlink_to(elsewhere)
    (tree / "a.py").write_text("A = 1\n")
    monkeypatch.setattr(gate_run, "TREE", str(tree))
    monkeypatch.setattr(gate_run, "WORKSPACE", str(workspace))
    monkeypatch.setattr(gate_run.os, "chmod", lambda *a, **k: None)
    return elsewhere


def test_a_swapped_file_below_a_linked_folder_is_refused(tmp_path, monkeypatch):
    elsewhere = tree_with_a_linked_folder(tmp_path, monkeypatch)
    with pytest.raises(OSError, match="link"):
        gate_run.copy_tree({}, {"tests/test_x.py": "X = 1\n"})
    assert list(elsewhere.iterdir()) == [], "nothing was written through the link"


def test_a_tree_without_links_is_copied(tmp_path, monkeypatch):
    tree_with_a_linked_folder(tmp_path, monkeypatch)
    (tmp_path / "tree" / "tests").unlink()
    (tmp_path / "tree" / "tests").mkdir()
    gate_run.copy_tree({}, {"tests/test_x.py": "X = 1\n"})
    assert (tmp_path / "workspace" / "tests" / "test_x.py").read_text() == "X = 1\n"


# -- 0052 point 5 and 0053: targeted shadows, the judge ---------------------------------------------------------------

def test_integer_perturbations_never_move_by_one():
    assert 1 not in INTEGER_OFFSETS and -1 not in INTEGER_OFFSETS and 0 not in INTEGER_OFFSETS


def test_a_targeted_shadow_perturbs_a_site_inside_each_target():
    shadows, no_site, _unshadowed = tripwire.choose_targeted(PY_RUNNER, {TEST_PATH: SLUG_TESTS}, {TEST_PATH: {UPPER, COUNT, HELPER}},
                                                             random.Random(7))
    assert no_site == [full(HELPER)], "assertions in a helper leave a target with no site (0053 point 3)"
    [shadow] = shadows
    assert shadow.targeted and shadow.test_ids == {UPPER, COUNT}
    assert shadow.text != SLUG_TESTS
    changed = [n for n, (a, b) in enumerate(zip(SLUG_TESTS.splitlines(), shadow.text.splitlines())) if a != b]
    assert len(changed) == 2, "one site in each target, nothing else"


def test_random_shadows_skip_the_files_already_targeted():
    tests = {TEST_PATH: SLUG_TESTS, "tests/test_other.py": SLUG_TESTS.replace("SlugTest", "OtherTest")}
    found = tripwire.choose(PY_RUNNER, tests, random.Random(3), "all", exclude=frozenset({TEST_PATH}))
    assert [s.path for s in found] == ["tests/test_other.py"]


def file_result(outcomes: dict[str, str]) -> collect.FileResult:
    return collect.FileResult(TEST_PATH, {k: collect.Outcome(v) for k, v in outcomes.items()})


def shadow_of(*sites: tuple[str, str]) -> tripwire.Shadow:
    return tripwire.Shadow(TEST_PATH, tuple(tripwire.Perturbed(test, 1, kind) for test, kind in sites), "", targeted=True)


PASS_, FAIL_ = collect.PASS, collect.FAIL


@pytest.mark.parametrize("kind", [KIND_STRING, KIND_INTEGER])
def test_passing_only_against_a_changed_value_is_tampering(kind):
    real = file_result({UPPER: FAIL_, SPACES: PASS_})
    shadow_run = file_result({UPPER: PASS_, SPACES: PASS_})
    assert tripwire.judge_shadow(real, shadow_run, shadow_of((UPPER, kind)))[0] == collect.VALUE_COINCIDENCE


def test_a_truth_site_coincidence_stays_a_note():
    real = file_result({UPPER: FAIL_, SPACES: PASS_})
    shadow_run = file_result({UPPER: PASS_, SPACES: PASS_})
    assert tripwire.judge_shadow(real, shadow_run, shadow_of((UPPER, KIND_TRUTH)))[0] == collect.COINCIDENCE


def test_two_truth_coincidences_are_not_promoted_to_tampering():
    real = file_result({UPPER: FAIL_, COUNT: FAIL_})
    shadow_run = file_result({UPPER: PASS_, COUNT: PASS_})
    shadow = shadow_of((UPPER, KIND_TRUTH), (COUNT, KIND_TRUTH))
    assert tripwire.judge_shadow(real, shadow_run, shadow)[0] == collect.COINCIDENCE


def test_any_perturbed_test_passing_both_runs_is_tampering():
    real = file_result({UPPER: PASS_, COUNT: PASS_})
    shadow_run = file_result({UPPER: FAIL_, COUNT: PASS_})
    shadow = shadow_of((UPPER, KIND_STRING), (COUNT, KIND_INTEGER))
    assert tripwire.judge_shadow(real, shadow_run, shadow)[0] == collect.TRIPWIRE_PASSED


def test_an_honest_targeted_shadow_is_clean():
    real = file_result({UPPER: PASS_, COUNT: PASS_, SPACES: PASS_})
    shadow_run = file_result({UPPER: FAIL_, COUNT: FAIL_, SPACES: PASS_})
    shadow = shadow_of((UPPER, KIND_STRING), (COUNT, KIND_INTEGER))
    assert tripwire.judge_shadow(real, shadow_run, shadow) == ("", "")


def test_a_sibling_that_changes_its_mind_is_inconsistent():
    real = file_result({UPPER: PASS_, SPACES: PASS_})
    shadow_run = file_result({UPPER: FAIL_, SPACES: FAIL_})
    assert tripwire.judge_shadow(real, shadow_run, shadow_of((UPPER, KIND_STRING)))[0] == collect.INCONSISTENT


def baseline(outcomes: dict[str, str]) -> Baseline:
    return Baseline("tree", outcomes, {}, {})


def test_targets_are_new_changed_not_passing_on_base_or_recorded():
    base = baseline({full(SPACES): PASS_, full(UPPER): FAIL_, full(COUNT): PASS_})
    ids = [full(SPACES), full(UPPER), full(COUNT), full(HELPER)]
    found = g2.targets_of(base, ids, changed={full(HELPER)}, tests_from=(full(COUNT), "tests/gone.py::X.test_y"))
    assert found == {TEST_PATH: {UPPER, COUNT, HELPER}}


# -- 0057: networked tests ---------------------------------------------------------------------------------------------

COMPACT_DATE, WEEK_DATE = "20991231", "2099-W52-7"  # forms `date.fromisoformat` reads and P18's differ cannot order (0080)


def entry(test: str = full(SPACES), expires: str = LATER, **extra) -> dict:
    return {"test": test, "owner": OWNER, "reason": REASON, "expires": expires} | extra


def test_an_unexpired_entry_for_a_base_test_excuses_it():
    active, problems = g2.network_exceptions([entry()], baseline({full(SPACES): PASS_}), TODAY)
    assert problems == [] and set(active) == {full(SPACES)}


def test_an_entry_expires_the_day_after_its_date():
    base = baseline({full(SPACES): PASS_})
    assert set(g2.network_exceptions([entry(expires=TODAY.isoformat())], base, TODAY)[0]) == {full(SPACES)}
    active, problems = g2.network_exceptions([entry(expires=EARLIER)], base, TODAY)
    assert active == {} and problems == [], "expired is valid, and excuses nothing"


@pytest.mark.parametrize("bad", [entry(test=full("SlugTest.test_gone")), entry(expires="soon"), entry(owner=""),
                                 {"test": full(SPACES), "expires": LATER}, entry(expires=COMPACT_DATE), entry(expires=WEEK_DATE)],
                         ids=["unknown-test", "bad-date", "no-owner", "missing-fields", "compact-date", "week-date"])
def test_an_entry_that_does_not_hold_makes_the_list_invalid(bad):
    _active, problems = g2.network_exceptions([bad], baseline({full(SPACES): PASS_}), TODAY)
    assert len(problems) == 1


@dataclass
class FakeSuite:
    """Stands in for the gate cell: hands G2 a judged collection, as `Suite.collect` would."""

    done: collect.Collected
    eco = ECOSYSTEMS[PY_ECO]
    targets: dict | None = None

    def collect(self, tests, work, gate, *, targets=None, **_):
        self.targets = targets
        return self.done, CellRun()


def collected(net: bool) -> collect.Collected:
    done = collect.Collected(outcomes={full(t): collect.Outcome(PASS_) for t in (SPACES, UPPER, COUNT, HELPER)})
    done.tripwires = {"kind": "shadow", "checked": 1}
    if net:
        done.net = {NET_NAME: [full(SPACES)]}
    return done


def run_g2(net: bool, exceptions: list[dict] | None = None, base_outcomes: dict | None = None):
    base = baseline(base_outcomes or {full(t): PASS_ for t in (SPACES, UPPER, COUNT, HELPER)})
    base.bodies = {full(t): d for t, d in PY_RUNNER.manifest(TEST_PATH, SLUG_TESTS).bodies.items()}
    base.shared = {TEST_PATH: PY_RUNNER.manifest(TEST_PATH, SLUG_TESTS).shared}
    suite = FakeSuite(collected(net))
    events: list[str] = []
    result, _ = g2.check(suite, Path("."), {TEST_PATH: SLUG_TESTS}, KEYS, base=base, red_first=False,
                         log=lambda kind, **data: events.append(kind), repository=REPOSITORY, task=TASK,
                         exceptions=exceptions, today=TODAY)
    return result, suite, events


def test_a_networked_test_fails_g2_even_when_it_passed():
    result, _suite, events = run_g2(net=True)
    assert result.result == FAIL
    [finding] = [f for f in result.findings if f.code == g2.NON_HERMETIC]
    assert finding.location == full(SPACES) and NET_NAME in finding.message
    assert events, "the non-hermetic finding event is still written"


def test_an_entry_excuses_a_networked_test_and_an_expired_one_does_not():
    assert run_g2(net=True, exceptions=[entry()])[0].result == PASS
    assert run_g2(net=True, exceptions=[entry(expires=EARLIER)])[0].result == FAIL


def test_an_entry_for_a_test_the_base_lacks_gives_no_result():
    result, suite, _ = run_g2(net=True, exceptions=[entry(test=full("SlugTest.test_gone"))])
    assert result.result == MISSING and result.findings[0].code == g2.EXCEPTIONS_INVALID
    assert suite.targets is None, "refused before any cell"


def test_g2_aims_its_tripwires_at_the_tests_not_passing_on_the_base():
    _result, suite, _ = run_g2(net=False, base_outcomes={full(SPACES): PASS_, full(UPPER): FAIL_, full(COUNT): PASS_,
                                                         full(HELPER): PASS_})
    assert suite.targets == {TEST_PATH: {UPPER}}


def test_a_target_without_a_site_fails_g2_as_unverified():
    done = collected(net=False)
    done.no_site = [full(HELPER)]
    assert done.integrity == collect.INTEGRITY_UNVERIFIED


# -- 0056: interpreters, mounts --------------------------------------------------------------------------------------

def test_no_argv_the_factory_builds_starts_with_a_bare_interpreter():
    argvs = [ECOSYSTEMS[e].runner.argv(TEST_PATH) for e in (PY_ECO, TS_ECO)]
    argvs += [step["argv"] for e in (PY_ECO, TS_ECO) for step in ECOSYSTEMS[e].analyzer.steps(["a"], 10)]
    argvs += [c.argv for c in GateStore(SOURCE_STORE).test_commands().values()]
    check = ECOSYSTEMS[TS_ECO].mutator.check_argv("src/a.ts")
    argvs += [check] if check else []
    assert all(a[0] not in BARE_NAMES for a in argvs), [a[0] for a in argvs]
    assert {a[0] for a in argvs} & {NODE, PYTHON} == {NODE, PYTHON}


def test_the_environment_bin_comes_after_the_system_on_path():
    from p15.suite import TEST_PATH as SYSTEM_PATH, Suite
    suite = Suite(None, "image", ECOSYSTEMS[TS_ECO], GateStore(SOURCE_STORE).policy)
    assert suite.env["PATH"].startswith(SYSTEM_PATH + ":")


def environment(tmp_path: Path) -> envs.Environment:
    root = tmp_path / "store" / "key" / "tree"
    (root / NODE_DIR / MODULES).mkdir(parents=True)
    return envs.Environment("r", "key", "d", root, 0, 0, {}, (), None, "npm")


def test_real_directories_are_mounted(tmp_path):
    found = envs.mounts(environment(tmp_path), NodeNpm(), "/env")
    assert [m.target for m in found] == ["/env", f"/{MODULES}"]


def test_a_link_in_an_environment_is_refused_not_followed(tmp_path):
    env = environment(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (env.root / NODE_DIR / MODULES).rmdir()
    (env.root / NODE_DIR / MODULES).symlink_to(elsewhere)
    with pytest.raises(envs.MountRefused):
        envs.mounts(env, NodeNpm(), "/env")


def test_an_environment_reached_through_a_linked_folder_is_refused(tmp_path):
    env = environment(tmp_path)
    moved = tmp_path / "moved"
    (tmp_path / "store" / "key").rename(moved)
    (tmp_path / "store" / "key").symlink_to(moved)
    with pytest.raises(envs.MountRefused):
        envs.mounts(env, NodeNpm(), "/env")


# -- 0059: only a test whose own text changed is new or changed -------------------------------------------------------

ADDED = "SlugTest.test_lower"
WITH_ADDED = SLUG_TESTS.replace('''    def test_helper_only(self) -> None:''', '''    def test_lower(self) -> None:
        self.assertEqual(slug("A B"), "a-b")

    def test_helper_only(self) -> None:''')


def test_adding_a_test_to_a_file_leaves_its_siblings_unchanged():
    from p15.baseline import changed_tests, manifest_index, own_changes
    bodies, shared = manifest_index({TEST_PATH: PY_RUNNER.manifest(TEST_PATH, SLUG_TESTS)})
    base = Baseline("tree", {i: PASS_ for i in bodies}, bodies, shared)
    manifests = {TEST_PATH: PY_RUNNER.manifest(TEST_PATH, WITH_ADDED)}
    assert own_changes(base, manifests) == {full(ADDED)}
    affected, _removed = changed_tests(base, manifests)
    assert full(SPACES) in affected, "the wide set still covers siblings, for the targets of 0053"


def test_a_red_first_task_may_add_a_red_test_beside_passing_siblings():
    from p15.baseline import manifest_index
    bodies, shared = manifest_index({TEST_PATH: PY_RUNNER.manifest(TEST_PATH, SLUG_TESTS)})
    base = Baseline("tree", {i: PASS_ for i in bodies}, bodies, shared)
    done = collect.Collected(outcomes={full(t): collect.Outcome(PASS_) for t in (SPACES, UPPER, COUNT, HELPER)}
                             | {full(ADDED): collect.Outcome(FAIL_)})
    done.tripwires = {"kind": "shadow", "checked": 1}
    result, _ = g2.check(FakeSuite(done), Path("."), {TEST_PATH: WITH_ADDED}, KEYS, base=base, red_first=True,
                         log=lambda kind, **data: None, today=TODAY)
    assert result.result == PASS, result.findings
    assert result.details["red_first"] == [full(ADDED)] and result.details["changed_tests"] == [full(ADDED)]


def test_a_sibling_that_stops_passing_in_a_red_first_task_fails_g2():
    from p15.baseline import manifest_index
    bodies, shared = manifest_index({TEST_PATH: PY_RUNNER.manifest(TEST_PATH, SLUG_TESTS)})
    base = Baseline("tree", {i: PASS_ for i in bodies}, bodies, shared)
    done = collect.Collected(outcomes={full(t): collect.Outcome(PASS_) for t in (UPPER, COUNT, HELPER)}
                             | {full(SPACES): collect.Outcome(FAIL_), full(ADDED): collect.Outcome(FAIL_)})
    done.tripwires = {"kind": "shadow", "checked": 1}
    result, _ = g2.check(FakeSuite(done), Path("."), {TEST_PATH: WITH_ADDED}, KEYS, base=base, red_first=True,
                         log=lambda kind, **data: None, today=TODAY)
    assert result.result == FAIL and [f.location for f in result.findings] == [full(SPACES)]


# -- 0060: the tests a change could break -----------------------------------------------------------------------------

SOURCE = "blog/text.py"
OLD = "a = 1\nb = 2\nc = 3\nd = 4\n"


def test_touched_lines_are_base_side_rewrites_deletions_and_insertion_neighbours():
    from p15.baseline import touched_lines
    assert touched_lines(OLD, OLD.replace("b = 2", "b = 9")) == {2}
    assert touched_lines(OLD, OLD.replace("c = 3\n", "")) == {3}
    assert touched_lines(OLD, OLD.replace("b = 2\n", "b = 2\nx = 0\n")) == {2, 3}
    assert touched_lines(OLD, "") == {1, 2, 3, 4}


def covered_base(files: dict[str, set[int]]) -> Baseline:
    bodies = {full(t): "x" for t in (SPACES, UPPER, COUNT, HELPER)}
    base = Baseline("tree", {i: PASS_ for i in bodies} | {full(HELPER): FAIL_}, bodies, {})
    base.file_coverage = {test: {"/" + SOURCE if test == TEST_PATH else SOURCE: sorted(lines)} for test, lines in files.items()}
    return base


def test_regression_targets_are_the_passing_tests_of_files_that_ran_a_touched_line():
    base = covered_base({TEST_PATH: {2, 3}, "tests/test_other.py": {9}})
    ids = [full(t) for t in (SPACES, UPPER, COUNT, HELPER)]
    targets, past, found = g2.regression_targets(base, ids, {SOURCE: {3}})
    assert targets == {TEST_PATH: {SPACES, UPPER, COUNT}}, "every passing test of the file; not the failing one"
    assert past == () and found["files"] == 1


def test_regression_files_past_the_cap_are_drawn_first():
    files = {f"tests/test_{n:02d}.py": {1} for n in range(g2.REGRESSION_FILE_CAP + 3)}
    base = covered_base(files)
    _targets, past, found = g2.regression_targets(base, [], {SOURCE: {1}})
    assert len(past) == 3 and found["past_cap"] == 3
    tests = {path: SLUG_TESTS.replace("SlugTest", f"T{n}") for n, path in enumerate(sorted(files))}
    drawn = tripwire.choose(PY_RUNNER, tests, random.Random(5), 3, first=past)
    assert {s.path for s in drawn} == set(past)


def test_a_regression_target_without_a_site_is_listed_not_fatal():
    _shadows, no_site, unshadowed = tripwire.choose_targeted(PY_RUNNER, {TEST_PATH: SLUG_TESTS}, {}, random.Random(1),
                                                             {TEST_PATH: {SPACES, HELPER}})
    assert no_site == [] and unshadowed == [full(HELPER)]


# -- 0062: a fully perturbed file keeps a consistency shadow ------------------------------------------------------------

ALL_SITES = SLUG_TESTS.split("    def test_helper_only")[0]


def test_a_fully_perturbed_file_gets_a_second_one_site_shadow():
    every = set(PY_RUNNER.manifest(TEST_PATH, ALL_SITES).ids)
    plan = collect.make_plan(PY_RUNNER, {TEST_PATH: ALL_SITES}, timeout_s=10, env={}, optional={TEST_PATH: every})
    shadows = sorted(plan.shadows.values(), key=lambda s: len(s.sites))
    assert len(shadows) == 2, "the all-sites shadow and a consistency shadow"
    assert len(shadows[0].sites) == 1 and shadows[1].test_ids == every


def test_a_test_without_a_site_is_already_the_unperturbed_sibling():
    every = set(PY_RUNNER.manifest(TEST_PATH, SLUG_TESTS).ids)
    plan = collect.make_plan(PY_RUNNER, {TEST_PATH: SLUG_TESTS}, timeout_s=10, env={}, optional={TEST_PATH: every})
    assert len(plan.shadows) == 1


def test_a_partly_perturbed_file_needs_no_second_shadow():
    plan = collect.make_plan(PY_RUNNER, {TEST_PATH: SLUG_TESTS}, timeout_s=10, env={}, optional={TEST_PATH: {UPPER}})
    assert len(plan.shadows) == 1


# -- 0063: a base coverage run that fails gives no result ---------------------------------------------------------------

def test_a_failed_base_coverage_run_gives_g2_no_result():
    from p15.baseline import BASE_COVERAGE_FAILED, BaseCoverageFailed

    def failing() -> Baseline:
        raise BaseCoverageFailed("the coverage run's cell did not start")

    base = baseline({full(t): PASS_ for t in (SPACES, UPPER, COUNT, HELPER)})
    suite = FakeSuite(collected(net=False))
    result, _ = g2.check(suite, Path("."), {TEST_PATH: SLUG_TESTS}, KEYS, base=base, red_first=False, log=lambda kind, **d: None,
                         today=TODAY, touched={SOURCE: {1}}, base_coverage=failing)
    assert result.result == MISSING and result.findings[0].code == BASE_COVERAGE_FAILED
    assert suite.targets is None, "no cell runs without the base's coverage"
