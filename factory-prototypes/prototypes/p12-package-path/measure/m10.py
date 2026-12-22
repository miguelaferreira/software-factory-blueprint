"""M10, build times: the same lock installed in a build cell from the registries directly, through a mirror that holds
nothing yet, and through one that holds everything (0144). The probe is corpus case 54.

    python m10.py locks                      # two locks of ordinary size, made once from M4's projects
    python m10.py apple-container            # the measurement, on one runtime
"""

from __future__ import annotations

import functools
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

from common import ECOSYSTEMS, NPM, PYPI, SNAPSHOT, finish, service, spread
from trees import DATES, PYTHON, RESOLVED, UV_PLATFORM, Reported, choose, mirrors, npm_registry, replay_rules, run

from adapters.environment.node_npm.adapter import NodeNpm
from adapters.environment.python_pip.adapter import PythonPip
from p15 import fixture

LOCKS, REPEATS, MIRROR_PORT = SNAPSHOT / "locks", 3, 18081
BUILDERS = {NPM: NodeNpm(), PYPI: PythonPip()}
DATE, COOLDOWN = DATES[-1], 7
NOWHERE = "http://direct.invalid"
PUBLIC = {f"{NOWHERE}/{NPM}/": "https://registry.npmjs.org/", f"{NOWHERE}/{PYPI}/simple/": "https://pypi.org/simple/"}
DIRECT, COLD, WARM = "direct", "mirror, nothing held", "mirror, everything held"


def middle(ecosystem: str) -> dict:
    """The project whose tree is closest to the median, among those no install script is part of."""
    scripts = {"core-js", "core-js-pure", "esbuild", "pre-commit", "union"}  # M9: refused by rule, so not installable here
    rows = sorted((r for r in json.loads(RESOLVED.read_text()) if r["ecosystem"] == ecosystem and r["date"] == DATE and r["cooldown"] == COOLDOWN and not r["reason"]
                   and not scripts & set(r["packages"])), key=lambda r: len(r["packages"]))
    return rows[len(rows) // 2]


def locks() -> int:
    LOCKS.mkdir(parents=True, exist_ok=True)
    _, port, _ = mirrors()
    projects = {(p["ecosystem"], p["name"]): p for p in choose()}
    for ecosystem in ECOSYSTEMS:
        row = middle(ecosystem)
        direct = projects[ecosystem, row["project"]]["manifests"][DATE]["direct"]
        base = f"http://127.0.0.1:{port}/{DATES.index(DATE)}/{COOLDOWN}/{ecosystem}"
        folder = Path(tempfile.mkdtemp())
        if ecosystem == NPM:
            (folder / "package.json").write_text(json.dumps({"name": "m10-project", "version": "1.0.0", "dependencies": direct}))
            code, text = run(["npm", "install", "--package-lock-only", "--ignore-scripts", "--no-audit", "--no-fund"], folder, npm_config_registry=npm_registry(DATE, COOLDOWN),
                             npm_config_cache=str(folder / ".cache"), npm_config_update_notifier="false", npm_config_fetch_retries="0")
            files = ("package.json", "package-lock.json")
        else:
            (folder / "in.txt").write_text("".join(f"{k}{v}\n" for k, v in direct.items()))
            code, text = run(["uv", "pip", "compile", "in.txt", "--index-url", f"{base}/simple/", "--only-binary", ":all:", "--python-version", PYTHON, "--python-platform", UV_PLATFORM,
                              "--no-header", "--no-annotate", "--generate-hashes", "-o", "requirements.lock", "--cache-dir", str(folder / ".cache"), "--python", sys.executable],
                             folder, UV_NO_CONFIG="1", UV_PYTHON_DOWNLOADS="never")
            files = ("requirements.lock",)
        if code:
            print(text[-600:])
            return 1
        for name in files:
            shutil.copyfile(folder / name, LOCKS / name)
        print(ecosystem, len(row["packages"]), "packages")
        shutil.rmtree(folder)
    return 0


def cases() -> dict[str, tuple[str, str, str]]:
    """name -> (ecosystem, lock, manifest)."""
    return {"npm, fixture repository": (NPM, fixture.TS_LOCK, fixture.TS_MANIFEST), "pypi, fixture repository": (PYPI, fixture.PY_FILES["requirements.lock"], ""),
            "npm, median project": (NPM, (LOCKS / "package-lock.json").read_text(), (LOCKS / "package.json").read_text()),
            "pypi, median project": (PYPI, (LOCKS / "requirements.lock").read_text(), "")}


def measure(kind: str) -> int:
    from adapters.fetch_sandbox.macos_sandbox_exec.adapter import MacosFetchSandbox
    from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
    from adapters.sandbox.interface import NETWORK_EGRESS, Mount
    from adapters.sandbox.podman.adapter import PodmanRuntime
    from factory.broker import BrokerServer, Catalog
    from factory.ledger import Ledger
    from factory.netsvc import RunRegistry, start_in_thread
    from factory.orchestrator import ensure_image
    from p12 import lists
    from p12.edge import MirrorEdge
    from p12.mirror import Mirror
    from p12.route import Packages
    from p12.upstream import Cached, live
    from p14.gatecell import ensure_gate_image, run_job
    runtime = {r.name: r for r in (AppleContainerRuntime, PodmanRuntime)}[kind]()
    runtime.ensure_ready()
    gate, cell = ensure_gate_image(runtime)[0], ensure_image(runtime, {})[0]
    names, reported, result = lists.load(service.STATE / "names", list(ECOSYSTEMS)), Reported(), {}
    hosts = frozenset().union(*(f.hosts for f in service.formats()))
    work = Path(tempfile.mkdtemp())
    serving = Packages(None)  # type: ignore[arg-type]
    server = BrokerServer(("0.0.0.0", MIRROR_PORT), ledger=Ledger(work / "l.jsonl"), registry=RunRegistry(), catalog=Catalog(), cell_tokens={}, packages=serving)
    start_in_thread(server)
    edge = MirrorEdge(runtime, serving, MIRROR_PORT, cell)

    def build(ecosystem: str, lock: str, manifest: str, mirror: str, network: str) -> float:
        builder, folder = BUILDERS[ecosystem], Path(tempfile.mkdtemp(dir=work))
        for sub in ("in", "out"):
            (folder / sub).mkdir()
        for name, data in builder.inputs(lock, manifest).items():
            (folder / "in" / name).write_bytes(data)
        steps = builder.build_steps(mirror)
        if mirror == NOWHERE:  # today's way: the registries themselves
            steps = [[functools.reduce(lambda a, kv: a.replace(*kv), PUBLIC.items(), argument) for argument in step] for step in steps]
        started = time.monotonic()
        done = run_job(runtime, gate, {"build": True, "steps": steps, "list_modules": False}, gate="environment", network=network, timeout_s=590,
                       mounts=[Mount(str(folder / "in"), "/build/in", read_only=True), Mount(str(folder / "out"), "/build/out", read_only=False)])
        seconds = time.monotonic() - started
        bad = [s for s in done.steps if s["exit_code"]]
        if done.error or bad:
            raise RuntimeError(done.error or bad[0]["output"][-700:])
        return seconds

    def mirrored(name: str, ecosystem: str, lock: str, manifest: str) -> float:
        started = time.monotonic()
        with edge.open("m10") as route:
            build(ecosystem, lock, manifest, route.mirror, route.network)
        return time.monotonic() - started
    try:
        for name, (ecosystem, lock, manifest) in cases().items():
            took: dict[str, list[float]] = {DIRECT: [], COLD: [], WARM: []}
            for i in range(REPEATS):
                took[DIRECT].append(build(ecosystem, lock, manifest, NOWHERE, NETWORK_EGRESS))
                fresh = Cached(live(work / f"fetch-{ecosystem}-{len(manifest)}-{i}", MacosFetchSandbox(), hosts), work / f"cache-{ecosystem}-{len(manifest)}-{len(lock)}-{i}", 3600.0)
                serving.mirror = Mirror(service.formats(), fresh, reported, names, rules=replay_rules(COOLDOWN))
                took[COLD].append(mirrored(name, ecosystem, lock, manifest))
                took[WARM].append(mirrored(name, ecosystem, lock, manifest))
                print(name, i, {k: round(v[-1], 1) for k, v in took.items()}, file=sys.stderr, flush=True)
            result[name] = {"packages": len(BUILDERS[ecosystem].packages(lock)), "seconds": {k: spread(v) for k, v in took.items()}}
    finally:
        server.shutdown()
        server.server_close()
        shutil.rmtree(work, ignore_errors=True)
    result["note"] = "seconds from start to finish, cell start and network included; the mirror's part has the sandboxed fetch of each document and archive"
    return finish(f"m10-build-times-{kind}", result, runtime=runtime)


if __name__ == "__main__":
    sys.exit(locks() if sys.argv[1:] == ["locks"] else measure(sys.argv[1]))
