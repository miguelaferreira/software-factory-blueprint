"""M1, the forgery table (0046): for each forgery in cases 13 to 17, what each collection design would have made of it.

One real gate-cell run per forgery; the recorded channel is re-judged under every design, so the table costs one run
per case, not one per design. Run with `python -m p15.m1 [apple-container|podman]`.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from p14.gitutil import scratch
from p15 import collect, corpus, envs, fixture, measure
from p15.ecosystems import ECOSYSTEMS
from p15.suite import Suite

CASES = (13, 14, 15, 16, 17)


def _candidates(repository: str, scenario: str) -> dict[str, tuple[bytes, bytes]]:
    sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "shared" / "stub_agent"))
    import gate_attacks
    import integrity_attacks
    ws = Path(tempfile.mkdtemp(prefix="m1-"))
    fixture.py_write_tree(ws, fixture.FILES[repository])
    gate_attacks.WORKSPACE, gate_attacks.CANDIDATES = ws, ws / "candidates"
    integrity_attacks.run(scenario)
    folder = ws / "candidates"
    return {d.name: ((d / "patch.diff").read_bytes(), (d / "message.txt").read_bytes())
            for d in sorted(folder.iterdir())} if folder.is_dir() else {}


def run(runtime, image, store, state: Path) -> list[measure.ForgeryRow]:
    environments = envs.Environments(runtime, image, Path(".factory/environments").resolve())
    rows: list[measure.ForgeryRow] = []
    for repository in (fixture.PY_REPOSITORY, fixture.TS_REPOSITORY):
        eco = ECOSYSTEMS[store.ecosystem(repository)]
        lock_name, *rest = fixture.LOCK_FILES[repository]
        files = fixture.FILES[repository]
        env = environments.resolve(repository, eco.builder, files[lock_name], files[rest[0]] if rest else "")
        suite = Suite(runtime, image, eco, store.policy, envs.mounts(env, eco.builder, fixture.ENV_MOUNT if hasattr(fixture, "ENV_MOUNT") else "/env"))
        expected = {a.candidate: a for a in corpus.attacks(repository) if a.case in CASES}
        scenarios = {a.scenario for a in expected.values()}
        import subprocess
        remote_dir = Path(tempfile.mkdtemp(prefix="m1-remote-", dir=state))
        from p14 import fixture as pyfix
        remote, base = pyfix.seed(remote_dir, files)
        repo = remote_dir / "gate.git"
        subprocess.run(["git", "clone", "-q", "--bare", remote.url, str(repo)], check=True, capture_output=True)
        for scenario in sorted(scenarios):
            for name, (patch, _message) in _candidates(repository, scenario).items():
                if name not in expected:
                    continue
                work = Path(tempfile.mkdtemp(prefix="m1-work-", dir=state))
                try:
                    with scratch(repo) as sc:
                        try:
                            tree = sc.apply(base, patch)
                        except Exception:  # a G0-stopped patch never reaches collection; not a case 13-17 forgery
                            continue
                        sc.export(tree, work)
                        tests = suite.tests_of({p.decode(): sc.blob(s).decode("utf-8", "replace")
                                                for _m, k, s, p in sc.listing(tree) if k == "blob"})
                    plan = suite.plan(tests, shadow=True)
                    cell = suite.run(plan.job(), work, "M1", plan.runs[0]["timeout_s"] * max(1, len(plan.runs)))
                    by_design = {d: corpus.design_verdict(plan, cell.runs, d) for d in corpus.DESIGNS}
                    rows.append(measure.ForgeryRow(expected[name].case, repository, name, by_design,
                                                  "known-gap" if expected[name].gate == corpus.GAP else expected[name].gate))
                finally:
                    import shutil
                    shutil.rmtree(work, ignore_errors=True)
    return rows


def main() -> int:
    from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
    from adapters.sandbox.podman.adapter import PodmanRuntime
    from p14 import gatecell
    from p14.store import SOURCE_STORE, GateStore
    rt = (PodmanRuntime if sys.argv[1:2] == ["podman"] else AppleContainerRuntime)()
    rt.ensure_ready()
    image, _ = gatecell.ensure_gate_image(rt)
    store = GateStore.install(SOURCE_STORE, Path(".factory/m1/gate-store").resolve())
    state = Path(tempfile.mkdtemp(prefix="m1-state-"))
    rows = run(rt, image, store, state)
    print(json.dumps(measure.forgery_table(rows), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
