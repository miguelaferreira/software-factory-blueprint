"""M9: how many packages run a script when installed or have no built archive for the cell, and whether the ones in real
trees work without their script (0139 rules 7 and 8).

    python m9.py            # shares, from metadata
    python m9.py --import   # also installs the script packages of M4's trees in a build cell with scripts off and
                            # imports each in a cell with no network
"""

from __future__ import annotations

import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import ECOSYSTEMS, NPM, SNAPSHOT, TOP, documents, finish, popular, share
from trees import FORMS, RESOLVED, Reported, Slim, facts_of, replay_rules

from p12.catalogue import MARK_MALICIOUS
from p12.rules import EVERY_VERSION
from p12.snapshot import inputs

IMPORTED = SNAPSHOT / "m9-imports.json"
WORKS, FAILS, NOT_INSTALLED = "works", "fails", "not-installed"
MIRROR_PORT = 18081
TRY = """
import json, subprocess, sys
found = {}
for name in json.load(open('/build/out/names.json')):
    code = "import(%s).then(() => process.exit(0), (e) => { console.error(e.code || e.name); process.exit(1); })" % json.dumps(name)
    done = subprocess.run(['node', '-e', code], cwd='/build/out/' + name.replace('/', '+'), capture_output=True, text=True, timeout=60)
    found[name] = [done.returncode, done.stderr.strip().splitlines()[-1][:60] if done.returncode and done.stderr.strip() else '']
print(json.dumps(found))
"""


def newest(facts):
    """The release a plain install picks: `latest`, or the newest final one."""
    form = FORMS[facts.ecosystem]
    if facts.latest in facts.releases:
        return facts.releases[facts.latest]
    final = [r for r in facts.releases.values() if not r.prerelease and not r.removed]
    return max(final, key=lambda r: form.order(r.version), default=None)


def older_built(facts) -> bool:
    """Whether an older final release has a wheel for the cell. A resolver takes that one, so nobody is asked."""
    return any(a.hash for r in facts.releases.values() if not r.prerelease and not r.removed for a in r.built)


def blocked(ecosystem: str, names: list[str], get, held: set[str]) -> dict[str, bool]:
    """name -> whether it needs an exception. Names the registry doesn't have any more are left out. A PyPI name whose
    newest release has no wheel for the cell but an older one does goes to `held` instead: it installs, at an older version."""
    def one(name: str):
        facts = facts_of(ecosystem, name, get)
        release = newest(facts) if facts else None
        if release is None:
            return name, None
        if ecosystem == NPM:
            return name, release.install_script
        if any(a.hash for a in release.built):
            return name, False
        if older_built(facts):
            held.add(name)
            return name, False
        return name, True
    with ThreadPoolExecutor(4) as pool:
        return {n: b for n, b in pool.map(one, names) if b is not None}


def importable(names: list[str]) -> dict[str, str]:
    """Each package installed alone with scripts off, then imported once with no network. Third-party code runs in the
    second cell only."""
    from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
    from adapters.sandbox.interface import NETWORK_NONE, Mount
    from factory.broker import BrokerServer, Catalog
    from factory.ledger import Ledger
    from factory.netsvc import RunRegistry, start_in_thread
    from factory.orchestrator import ensure_image
    from p12 import lists, service
    from p12.edge import MirrorEdge
    from p12.mirror import Mirror
    from p12.route import Packages
    from p14.gatecell import ensure_gate_image, run_job
    runtime = AppleContainerRuntime()
    runtime.ensure_ready()
    gate, cell = ensure_gate_image(runtime)[0], ensure_image(runtime, {})[0]
    mirror = Mirror(service.formats(), documents(), Reported(), lists.load(service.STATE / "names", list(ECOSYSTEMS)), rules=replay_rules(7))
    packages = Packages(mirror)
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "out"
        out.mkdir()
        (out / "names.json").write_text(json.dumps(names))
        server = BrokerServer(("0.0.0.0", MIRROR_PORT), ledger=Ledger(Path(folder) / "l.jsonl"), registry=RunRegistry(), catalog=Catalog(), cell_tokens={}, packages=packages)
        start_in_thread(server)
        mounts = [Mount(str(out), "/build/out", read_only=False)]
        try:
            with MirrorEdge(runtime, packages, MIRROR_PORT, cell).open("m9") as route:
                script = "for n in " + " ".join(names) + ("; do d=/build/out/$(echo $n | tr / +); mkdir -p $d; cd $d; echo '{}' > package.json; "
                         f"npm install --ignore-scripts --no-audit --no-fund --registry {route.mirror}/npm/ --cache /build/out/.cache $n >/dev/null 2>&1 || touch failed; done")
                run = run_job(runtime, gate, {"build": True, "steps": [["sh", "-c", script]], "list_modules": False}, gate="environment", network=route.network,
                              timeout_s=590, mounts=mounts, cpus=6, memory="6g")
            if run.error:
                raise RuntimeError(run.error)
        finally:
            server.shutdown()
        missing = {n for n in names if (out / n.replace("/", "+") / "failed").exists()}
        run = run_job(runtime, gate, {"build": True, "steps": [["python3", "-c", TRY]], "list_modules": False}, gate="environment", network=NETWORK_NONE,
                      timeout_s=590, mounts=mounts, cpus=6, memory="6g")
        if run.error or run.steps[0]["exit_code"]:
            raise RuntimeError(run.error or run.steps[0]["output"][-400:])
        found = json.loads(run.steps[0]["output"])
    return {n: NOT_INSTALLED if n in missing else WORKS if found[n][0] == 0 else f"{FAILS} {found[n][1]}".strip() for n in names}


def main() -> int:
    get, top, trees, result, reported = Slim(documents()).get, popular(), json.loads(RESOLVED.read_text()), {}, Reported()
    for ecosystem in ECOSYSTEMS:
        held_trees, held_top = set(), set()
        in_trees = blocked(ecosystem, sorted({n for r in trees if r["ecosystem"] == ecosystem for n in r["packages"]}), get, held_trees)
        most_used = blocked(ecosystem, top[ecosystem][:TOP], get, held_top)
        hit = sorted(n for n, b in in_trees.items() if b)
        per_tree = [sum(in_trees.get(n, False) for n in r["packages"]) for r in trees if r["ecosystem"] == ecosystem and r["cooldown"] == 0 and not r["reason"]]
        result[ecosystem] = {"needs": "an install script" if ecosystem == NPM else "a build from source", "in_real_trees": share(len(hit), len(in_trees)), "names": hit,
                             "most_used_1000": share(sum(most_used.values()), len(most_used)), "trees_with_at_least_one": share(sum(n > 0 for n in per_tree), len(per_tree))}
        if ecosystem != NPM:
            result[ecosystem] |= {"held_to_an_older_release_in_trees": share(len(held_trees), len(in_trees)), "held_names": sorted(held_trees),
                                  "held_to_an_older_release_most_used": share(len(held_top), len(most_used)), "not_built_most_used": sorted(n for n, b in most_used.items() if b)}
    if "--import" in sys.argv:
        names = [n for n in result[NPM]["names"] if not reported.marks(NPM, n, MARK_MALICIOUS) & {EVERY_VERSION}]
        IMPORTED.write_text(json.dumps(importable(names), indent=1))
    if IMPORTED.is_file():
        found = json.loads(IMPORTED.read_text())
        result[NPM]["imported_with_scripts_off"] = {"works": share(sum(v == WORKS for v in found.values()), len(found)), "others": {n: v for n, v in found.items() if v != WORKS}}
    result["note"] = "an import shows that a package loads, not that every function works; names on PyPI without a wheel can't be tried: the rule refuses them"
    return finish("m9-scripts-and-wheels", result, inputs=inputs(RESOLVED))


if __name__ == "__main__":
    sys.exit(main())
