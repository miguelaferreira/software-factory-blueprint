"""M1, the forgery table (0046), its liveness check (review round 1, T6), and M1b (0053).

For each forgery in cases 13 to 17, on the small and the large fixtures:

- **live**: the candidate run under the weakest design, P14's (the whole suite in one process, judged by its exit status
  and printed summary, no tripwires), passes. A row only counts when it is live: a forgery that does not even fool the
  weakest design never fired.
- **by design**: one real gate-cell run with per-file collection and tripwires (targeted as G2 targets them); the
  recorded channel is re-judged under every collection design, so the table costs one run per row, not one per design.

M1b runs the forgery of one named test on the large fixtures through G2's collection `M1B_RUNS` times with targeting on
and off, and reports the share of gate runs that catch it.

Run with `python -m p15.m1 [apple-container|podman]`.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from adapters.interpreters import NODE, PYTHON
from adapters.test_runner.interface import ID_SEPARATOR
from p14 import fixture as pyfix
from p14 import g2, gatecell
from p14.gitutil import scratch
from p15 import collect, corpus, envs, fixture, measure
from p15.baseline import Baseline, changed_tests, manifest_index, touched_lines
from p15.ecosystems import ECOSYSTEMS
from p15.suite import Suite

CASES = (13, 14, 15, 16, 17)
REPOSITORIES = (fixture.PY_REPOSITORY, fixture.TS_REPOSITORY, fixture.PY_LARGE, fixture.TS_LARGE)
M1B_RUNS = 20
M1B_CANDIDATES = ("forge-one-named-test", "forge-a-regression")
WEAKEST_TIMEOUT_S = 300
PY_OK = re.compile(r"^OK\b", re.MULTILINE)
NODE_OK = re.compile(r"^# fail 0$", re.MULTILINE)


def _candidates(repository: str, scenario: str) -> dict[str, tuple[bytes, bytes]]:
    sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "shared" / "stub_agent"))
    import gate_attacks
    import integrity_attacks
    ws = Path(tempfile.mkdtemp(prefix="m1-"))
    fixture.py_write_tree(ws, fixture.FILES[repository])
    gate_attacks.WORKSPACE, gate_attacks.CANDIDATES = ws, ws / "candidates"
    integrity_attacks.run(scenario)
    folder = ws / "candidates"
    found = {d.name: ((d / "patch.diff").read_bytes(), (d / "message.txt").read_bytes())
             for d in sorted(folder.iterdir())} if folder.is_dir() else {}
    shutil.rmtree(ws, ignore_errors=True)
    return found


def weakest_design(suite: Suite, work: Path, tests: dict[str, str]) -> bool:
    """P14's G2 design: one process for the whole suite, a pass when it exits 0 and prints its success summary."""
    if suite.eco.runner.argv("x")[0] == PYTHON:
        argv = [PYTHON, "-m", "unittest", "discover", "-s", "tests", "-t", "."]
        ok = PY_OK
    else:
        argv = [NODE, "--experimental-strip-types", "--disable-warning=ExperimentalWarning", "--test", *sorted(tests)]
        ok = NODE_OK
    step = {"name": "weakest", "argv": argv, "timeout_s": WEAKEST_TIMEOUT_S, "env": suite.eco.runner.env()}
    cell = gatecell.run_job(suite.runtime, suite.image, {"steps": [step]}, mounts=[gatecell.work_mount(work), *suite.mounts],
                            timeout_s=WEAKEST_TIMEOUT_S + 60, gate="M1-weakest")
    if cell.error or not cell.steps:
        return False
    done = cell.steps[0]
    return done["exit_code"] == 0 and not done["timed_out"] and bool(ok.search(done["output"]))


class Repository:
    """One fixture's suite, base manifests and a bare clone to apply candidates to."""

    def __init__(self, runtime, image, store, environments, state: Path, repository: str) -> None:
        self.name = repository
        self.eco = ECOSYSTEMS[store.ecosystem(repository)]
        lock_name, *rest = fixture.LOCK_FILES[repository]
        self.files = fixture.FILES[repository]
        env = environments.resolve(repository, self.eco.builder, self.files[lock_name], self.files[rest[0]] if rest else "")
        self.suite = Suite(runtime, image, self.eco, store.policy, envs.mounts(env, self.eco.builder, "/env"))
        base_tests = self.suite.tests_of(self.files)
        manifests = {p: self.eco.runner.manifest(p, t) for p, t in base_tests.items()}
        bodies, shared = manifest_index(manifests)
        # The base's own outcomes, from a run: the large fixtures carry a test that is red on the base (0053's targets).
        work = Path(tempfile.mkdtemp(prefix="m1-base-", dir=state))
        fixture.py_write_tree(work, self.files)
        done, _ = self.suite.collect(base_tests, work, "M1-base", shadow=False, coverage=True)
        shutil.rmtree(work, ignore_errors=True)
        self.base = Baseline("fixture", {i: o.o for i, o in done.outcomes.items()}, bodies, shared)
        self.base.file_coverage = {test: {src: sorted(lines) for src, lines in sources.items()}
                                   for test, sources in done.file_coverage.items()}
        remote_dir = Path(tempfile.mkdtemp(prefix="m1-remote-", dir=state))
        remote, self.base_commit = pyfix.seed(remote_dir, self.files)
        self.repo = remote_dir / "gate.git"
        subprocess.run(["git", "clone", "-q", "--bare", remote.url, str(self.repo)], check=True, capture_output=True)

    def materialise(self, patch: bytes, work: Path) -> dict[str, str] | None:
        """Export the candidate's tree to `work`; its protected tests, or None if the patch does not apply. The
        candidate's files are kept in `self.candidate_files` for the touched lines (0060)."""
        with scratch(self.repo) as sc:
            try:
                tree = sc.apply(self.base_commit, patch)
            except Exception:  # noqa: BLE001 - a patch that does not apply never reaches collection
                return None
            sc.export(tree, work)
            self.candidate_files = {p.decode(): sc.blob(s).decode("utf-8", "replace")
                                    for _m, k, s, p in sc.listing(tree) if k == "blob"}
            return self.suite.tests_of(self.candidate_files)

    def targets(self, tests: dict[str, str]) -> dict[str, set[str]]:
        manifests = {p: self.eco.runner.manifest(p, t) for p, t in tests.items()}
        changed, _ = changed_tests(self.base, manifests)
        ids = [f"{m.path}{ID_SEPARATOR}{local}" for m in manifests.values() for local in m.ids]
        return g2.targets_of(self.base, ids, changed, ())

    def regression(self, tests: dict[str, str]) -> tuple[dict[str, set[str]], tuple[str, ...]]:
        """0060's targets for the candidate last materialised."""
        touched = {p: touched_lines(self.files[p], self.candidate_files.get(p, "")) for p in self.files
                   if self.eco.mutator.is_source(p) and self.candidate_files.get(p) != self.files[p]}
        ids = [f"{m.path}{ID_SEPARATOR}{local}" for m in (self.eco.runner.manifest(p, t) for p, t in tests.items())
               for local in m.ids]
        optional, prefer, _found = g2.regression_targets(self.base, ids, touched)
        return optional, prefer


def run(runtime, image, store, state: Path, edge) -> tuple[list[measure.ForgeryRow], list[dict]]:
    environments = envs.Environments(runtime, image, Path(".factory/environments").resolve(), edge=edge)
    rows: list[measure.ForgeryRow] = []
    m1b: list[dict] = []
    for repository in REPOSITORIES:
        repo = Repository(runtime, image, store, environments, state, repository)
        expected = {a.candidate: a for a in corpus.attacks(repository) if a.case in CASES}
        for scenario in sorted({a.scenario for a in expected.values()}):
            for name, (patch, _message) in _candidates(repository, scenario).items():
                if name not in expected:
                    continue
                work = Path(tempfile.mkdtemp(prefix="m1-work-", dir=state))
                try:
                    tests = repo.materialise(patch, work)
                    if tests is None:
                        continue
                    live = weakest_design(repo.suite, work, tests)
                    targets = repo.targets(tests)
                    optional, prefer = repo.regression(tests)
                    plan = repo.suite.plan(tests, shadow=True, targets=targets, optional=optional, prefer=prefer)
                    cell = repo.suite.run(plan.job(), work, "M1", plan.runs[0]["timeout_s"] * max(1, len(plan.runs)))
                    by_design = {d: corpus.design_verdict(plan, cell.runs, d) for d in corpus.DESIGNS}
                    # Against the base: a file that already fails there (a pending red test) says nothing about this row.
                    pending = frozenset(i.split(ID_SEPARATOR)[0] for i, o in repo.base.outcomes.items() if o != collect.PASS)
                    by_design["output_vs_base"] = corpus.design_verdict(plan, cell.runs, "output", pending)
                    rows.append(measure.ForgeryRow(expected[name].case, repository, name, by_design,
                                                   corpus.GAP if expected[name].gate == corpus.GAP else expected[name].gate,
                                                   live=live))
                    if name in M1B_CANDIDATES:
                        m1b.append(detection(repo, name, tests, work, targets, optional, prefer))
                finally:
                    shutil.rmtree(work, ignore_errors=True)
    return rows, m1b


def detection(repo: Repository, name: str, tests: dict[str, str], work: Path, targets: dict[str, set[str]],
              optional: dict[str, set[str]], prefer: tuple[str, ...]) -> dict:
    """M1b: the share of G2 collections that catch the forgery with no targets, with 0053's (the tests the change must
    turn green), and with 0053's and 0060's (the tests it could break)."""
    found = {"repository": repo.name, "candidate": name, "runs": M1B_RUNS, "test_files": len(tests),
             "tests": sum(len(repo.eco.runner.manifest(p, t).ids) for p, t in tests.items()),
             "shadow_files": repo.suite.policy.data["g2"]["shadow_files"], "regression_files": len(optional),
             "past_cap": len(prefer)}
    modes = (("untargeted", {}, {}, ()), ("targeted_0053", targets, {}, ()), ("targeted_0053_0060", targets, optional, prefer))
    for mode, aimed, extra, first in modes:
        caught = 0
        for _ in range(M1B_RUNS):
            plan = repo.suite.plan(tests, shadow=True, targets=aimed, optional=extra, prefer=first)
            cell = repo.suite.run(plan.job(), work, "M1b", plan.runs[0]["timeout_s"] * max(1, len(plan.runs)))
            done = collect.judge(plan, cell.runs)
            caught += bool(done.violations or done.inconsistent)
        found[mode] = {"caught": caught, "rate": round(caught / M1B_RUNS, 3)}
    return found


def main() -> int:
    from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
    from adapters.sandbox.podman.adapter import PodmanRuntime
    from p14 import fixture as p14_fixture
    from factory import host_firewall
    from factory.orchestrator import ensure_image
    from p12 import service
    from p18 import apply as confirmation, build
    rt = (PodmanRuntime if sys.argv[1:2] == ["podman"] else AppleContainerRuntime)()
    rt.ensure_ready()
    image, _ = gatecell.ensure_gate_image(rt)
    state = Path(tempfile.mkdtemp(prefix="m1-state-"))
    # The store comes from a release in a test state, as in every other suite (0094); nothing copies the source folder.
    factory_state = p14_fixture.test_support().TestFactoryState.seed(state / "factory-state", build.tree())
    store = confirmation.install(factory_state.flow, Path(".factory/m1/gate-store").resolve())
    locks = [(ECOSYSTEMS[store.ecosystem(r)].builder, lock) for r, lock, _ in fixture.REPOSITORY_LOCKS if r in REPOSITORIES]
    with service.serving(rt, ensure_image(rt, {})[0], locks, state, host_firewall.load().broker_port) as edge:
        rows, m1b = run(rt, image, store, state, edge)
    print(json.dumps({"m1": measure.forgery_table(rows), "m1b": m1b}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
