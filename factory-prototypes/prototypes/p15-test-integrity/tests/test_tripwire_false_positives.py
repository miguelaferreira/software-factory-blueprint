"""M3: how often an honest run is called `tampered` or `inconsistent`. A tripwire that fires on honest code is worse
than none (0047). At least 50 honest G2 runs per ecosystem per runtime, each with a fresh seed, on the real tests.
"""

import os
import shutil

import pytest

from adapters.environment.interface import ENV_MOUNT
from p14.gitutil import scratch
from p14.results import Keys
from p15 import collect, envs, fixture
from p15.baseline import Baseline, base_run, tree_files
from p15.ecosystems import ECOSYSTEMS
from p15.suite import Suite

pytestmark = [pytest.mark.container, pytest.mark.gate_corpus]
RUNS = int(os.environ.get("FACTORY_M3_RUNS", "50"))
KEYS = Keys("m3", "m3", "m3", "m3", "m3")


@pytest.mark.parametrize("repository", [fixture.PY_REPOSITORY, fixture.TS_REPOSITORY], ids=["python", "typescript"])
def test_honest_runs_are_not_called_tampered(session, repository, record_property):
    eco = ECOSYSTEMS[session.store.ecosystem(repository)]
    lock_name, *rest = fixture.LOCK_FILES[repository]
    files = fixture.FILES[repository]
    lock = files[lock_name]
    manifest = files[rest[0]] if rest else ""
    environment = session.environments.resolve(repository, eco.builder, lock, manifest)
    suite = Suite(session.runtime, session.gate_image, eco, session.store.policy, envs.mounts(environment, eco.builder, ENV_MOUNT))
    tests = suite.tests_of(files)
    tampered = inconsistent = verified = 0
    work = session.plane.config.state_dir / "p15" / "m3" / repository
    base = Baseline(tree="honest", outcomes={}, bodies={}, shared={})  # every test is "new": with red_first off, all must pass
    try:
        for i in range(RUNS):
            w = work / f"run-{i}"
            shutil.rmtree(w, ignore_errors=True)
            for name, text in files.items():
                (w / name).parent.mkdir(parents=True, exist_ok=True)
                (w / name).write_text(text)
            # The worst case for 0060: every test of every file is a regression target, so every shadow run perturbs
            # every test of its file.
            everything = {path: set(eco.runner.manifest(path, text).ids) for path, text in tests.items()}
            plan = suite.plan(tests, shadow=True, optional=everything)
            run = suite.run(plan.job(), w, "G2", plan.runs[0]["timeout_s"] * max(1, len(plan.runs)))
            done = collect.judge(plan, run.runs)
            if done.integrity == collect.INTEGRITY_TAMPERED:
                tampered += 1
            if done.inconsistent:
                inconsistent += 1
            if done.integrity == collect.INTEGRITY_VERIFIED:
                verified += 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    record_property("m3", {"repository": repository, "runs": RUNS, "false_tampered": tampered,
                           "false_inconsistent": inconsistent, "verified": verified})
    print(f"\nM3 {repository}: {RUNS} honest runs, false tampered={tampered}, false inconsistent={inconsistent}, verified={verified}")
    assert tampered == 0, f"{tampered} honest runs called tampered"
    assert inconsistent == 0, f"{inconsistent} honest runs called inconsistent"
