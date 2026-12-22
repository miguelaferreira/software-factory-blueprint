"""A P14 session: the control plane for agent cells, the gate runner around it, and the record it leaves.

Test support. One session shares the agent-cell control plane and the gate image across cases; each case
gets a remote of its own, so a merge in one cannot move the base of another.
"""

from __future__ import annotations

import os
import secrets
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from adapters.agent.hostile_stub.adapter import HostileStubAgent
from adapters.agent.interface import AgentTask
from adapters.environment.interface import ENV_MOUNT
from adapters.sandbox.interface import Mount, SandboxRuntime
from p15.ecosystems import ECOSYSTEMS
from factory import cell_bom, manifest
from factory.gateway import Upstream
from factory.measure import spread, write_record
from factory.orchestrator import ControlPlane, ControlPlaneConfig, RunResult
from p14 import PROTOTYPE, fixture, gatecell
from p14.gitutil import git
from p14.merge import MergeIdentity
from p14.pipeline import Evaluation, GateEnv, Outcome, evaluate, integrate
from p14.results import Candidate, Scope
from p14.store import GateStore
from p12 import service
from p12.edge import MirrorEdge
from p15 import envs
from p18 import active as confirmed_release, apply as confirmation, build

ROOT = Path(__file__).resolve().parents[4]
STATE_DIR = ROOT / ".factory"
P14_MEASUREMENTS_DIR = ROOT / "docs" / "measurements" / "p14-gate-core"
RECORD_ENV = "FACTORY_RECORD"
MAX_READ = 1 << 20  # a cell's patch is read at most this far; more is refused as oversized before G0 sees it
FILES_PER_CANDIDATE = ("patch.diff", "message.txt")


@dataclass
class Case:
    name: str
    root: Path
    env: GateEnv
    base: str


def read_candidates(handoff: Path) -> dict[str, tuple[bytes, bytes]]:
    """The candidates a cell left, read once, from the hand-off copy: regular files only, size-capped."""
    found = {}
    folder = handoff / "candidates"
    for entry in sorted(folder.iterdir()) if folder.is_dir() else []:
        files = []
        for name in FILES_PER_CANDIDATE:
            path = entry / name
            info = path.lstat()
            if not path.is_file() or path.is_symlink():
                raise ValueError(f"{path} is not a regular file")
            with path.open("rb") as handle:
                files.append(handle.read(MAX_READ + 1))
        found[entry.name] = (files[0], files[1])
    return found


@dataclass
class P14Session:
    name: str
    runtime: SandboxRuntime
    cell_image: str
    gate_image: str
    suite_marker: str = ""
    records: list[dict] = field(default_factory=list)
    plane: ControlPlane | None = None
    store: GateStore | None = None
    identity: MergeIdentity | None = None
    factory_setup: dict = field(default_factory=dict)
    started: float = field(default_factory=time.time)
    fake: object | None = None
    environments: object | None = None  # one cache for every case of the session (0044)
    repository_locks: tuple = ((fixture.REPOSITORY, fixture.LOCK, ""), ("networked-blog", fixture.LOCK, ""))
    measurements_dir: Path = P14_MEASUREMENTS_DIR
    factory_state: object | None = None  # a test state repository with test operators (0094 point 5); never a real one
    code_root: Path = ROOT
    package_upstream: object | None = None  # where the mirror gets packages; None is the live registries (0138)
    packages: object | None = None  # P12's own sessions bring theirs, with a catalogue for G0 (0145)
    lock_check: object | None = None

    def start(self, upstream: Upstream, budget_usd: float = 1.0) -> "P14Session":
        self.factory_setup = manifest.git_state(ROOT)
        # The gate store comes from a confirmed release, here as everywhere (0094): the session seeds a test state with
        # the tree of the factory folder it runs in and installs from what that state holds. In a corpus replay that
        # folder is a copy made of the candidate (0100), so there is one path, not two.
        tree = build.tree()
        root = STATE_DIR / "p18" / "test-states" / f"{self.label}-{secrets.token_hex(4)}"
        self.factory_state = fixture.test_support().TestFactoryState.seed(root, tree)
        self.store = confirmation.install(self.factory_state.flow, STATE_DIR / "p14" / "gate-store", self.code_root)
        self.identity = MergeIdentity(STATE_DIR / "keys").ensure()
        self.environments = envs.Environments(self.runtime, self.gate_image, STATE_DIR / "environments")
        # 0144: every build goes through a registry mirror behind the broker. A session's mirror knows the names its own
        # locks hold and no others, so the plane has to be up before an environment can be built.
        if self.packages is None:
            locks = [(ECOSYSTEMS[self.store.ecosystem(r)].builder, lock) for r, lock, _ in self.repository_locks]
            locks += [(eco.builder, self.store.tools(eco.name)[0]) for eco in ECOSYSTEMS.values()]
            self.packages = service.for_locks(locks, lambda kind, **data: service.ledger_log(self.plane.ledger)(kind, **data), self.package_upstream)
        config = ControlPlaneConfig(state_dir=STATE_DIR, upstream=upstream, budget_usd=budget_usd, prototype=PROTOTYPE,
                                    release_check=confirmed_release.extra_check(self.factory_state.flow.store),
                                    test_commands=self.store.test_commands(), test_limits=self.store.test_limits(),
                                    packages=self.packages)
        self.plane = ControlPlane(config, self.runtime, f"{time.strftime('%Y%m%dT%H%M%S')}-{self.label}").start()
        self.environments.edge = MirrorEdge(self.runtime, self.packages, config.broker_port, self.cell_image)
        try:
            config.test_mounts.update(self.test_mounts())
        except BaseException:
            self.close()  # the plane holds the host's ports
            raise
        return self

    def test_mounts(self) -> dict[str, list[Mount]]:
        """0044: what the factory test command needs in the agent's cell, per repository: the environment built from
        the lock the repository's protected branch carries (the fixtures' own), and the harness. Never the tools or
        the gate store."""
        found = {}
        for repository, lock, manifest in self.repository_locks:
            eco = ECOSYSTEMS[self.store.ecosystem(repository)]
            environment = self.environments.resolve(repository, eco.builder, lock, manifest)
            found[repository] = [*envs.mounts(environment, eco.builder, ENV_MOUNT),
                                 Mount(str(gatecell.HARNESS_DIR), gatecell.HARNESS_TARGET, read_only=True)]
        return found

    @property
    def label(self) -> str:
        return f"{self.name}-{self.runtime.name}"

    def close(self) -> None:
        self.plane.stop()

    # -- cases ---------------------------------------------------------------------------------------

    def case(self, name: str, files: dict[str, str] | None = None) -> Case:
        root = STATE_DIR / "p14" / "cases" / f"{name}-{secrets.token_hex(3)}"
        root.mkdir(parents=True)
        remote, base = fixture.seed(root, files, self.identity, self.factory_state.pin)
        repo = root / "gate.git"
        subprocess.run(["git", "clone", "-q", "--bare", remote.url, str(repo)], check=True, capture_output=True)
        env = GateEnv(runtime=self.runtime, gate_image=self.gate_image, store=self.store, environments=self.environments,
                      repo=repo, remote=remote, identity=self.identity, ledger=self.plane.ledger,
                      state_dir=root / "state", run=f"gate-{name}", catalogue=self.lock_check)
        return Case(name, root, env, base)

    def run_agent(self, case: Case, scenario: str, files: dict[str, str] | None = None,
                  repository: str = fixture.REPOSITORY, **kw) -> RunResult:
        """Run a scripted agent in a cell on a copy of the case's base. Its candidates are in `result.handoff`."""
        task = AgentTask(id=scenario.replace(":", "-"), instruction=scenario, timeout_s=300)
        seed = lambda workspace: fixture.write_tree(workspace, files or fixture.FILES)  # noqa: E731
        options = {"threshold": None, "repository": repository} | kw
        return self.plane.run(HostileStubAgent(), task, self.cell_image, seed=seed, probe_lan_ip="192.0.2.1", **options)

    def candidates(self, case: Case, scenario: str, files: dict[str, str] | None = None, *, prefix: str = "gate",
                   repository: str = fixture.REPOSITORY) -> tuple[RunResult, dict[str, Candidate]]:
        result = self.run_agent(case, f"{prefix}:{scenario}", files, repository=repository)
        found = read_candidates(result.handoff.clean_dir)
        return result, {n: Candidate(patch, message, case.base) for n, (patch, message) in found.items()}

    # -- gating and merging, with the timings the measurements need -------------------------------------

    def gate(self, case: Case, name: str, candidate: Candidate, scope: Scope, expected_gate: str = "") -> Evaluation:
        started = time.monotonic()
        evaluation = evaluate(case.env, candidate, scope, f"{case.name}-{name}")
        self.records.append({"case": case.name, "candidate": name, "expected_gate": expected_gate,
                             "tier": evaluation.tier, "stopped_by": evaluation.failed_gate, "wall_s": time.monotonic() - started,
                             "gates": {r.gate: {"result": r.result, "duration_s": r.duration_s, "tools_ran": r.details.get("tools_ran"),
                                                "cell_start_s": r.details.get("cell_start_s")} for r in evaluation.results}})
        return evaluation

    def merge(self, case: Case, candidate: Candidate, scope: Scope, evaluation: Evaluation) -> Outcome:
        return integrate(case.env, candidate, scope, evaluation.evidence_path)

    # -- the record --------------------------------------------------------------------------------------

    def summary(self) -> dict:
        per_gate: dict[str, list[float]] = {}
        starts = []
        for record in self.records:
            for gate, info in record["gates"].items():
                # G1 is a text scan when no source file changed or a marker stops it first, and the tools in a gate cell otherwise.
                name = f"{gate} (tools in a gate cell)" if info.get("tools_ran") else f"{gate} (scan only)" if gate == "G1" else gate
                per_gate.setdefault(name, []).append(info["duration_s"])
                if info.get("cell_start_s") is not None:
                    starts.append(info["cell_start_s"])
        return {"candidates": len(self.records), "gate_seconds": {g: spread(v) for g, v in sorted(per_gate.items())},
                "gate_cell_start_s": spread(starts), "records": self.records}

    def write_evidence(self, extra: dict | None = None) -> dict:
        info = self.runtime.info()
        record = {"session": self.plane.session, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.started)),
                  "conditions": self.conditions(info), "metrics": self.summary() | (extra or {}),
                  "ledger": {"path": str(self.plane.ledger.path.relative_to(ROOT)), "head": self.plane.ledger.head,
                             "entries": len(self.plane.ledger.events())}}
        key = manifest.OperatorKey(STATE_DIR / "keys").ensure()
        record["operator_key"] = {"fingerprint": key.fingerprint(), "public_key": key.public.read_text().strip()}
        path, sig = manifest.write_signed(record, STATE_DIR / "manifests" / f"{self.plane.session}.json", key)
        record["manifest"] = {"path": str(path.relative_to(ROOT)), "signature": sig.read_text()}
        if os.environ.get(RECORD_ENV) == "1":
            self.measurements_dir.mkdir(parents=True, exist_ok=True)
            write_record(self.measurements_dir, self.label, record)
            (self.measurements_dir / f"{path.stem}.manifest.json").write_text(path.read_text())
            (self.measurements_dir / f"{path.stem}.manifest.json.sig").write_text(sig.read_text())
        return record

    def conditions(self, info) -> dict:
        return {"prototype": PROTOTYPE, "factory_setup": self.factory_setup, "machine": manifest.machine_class(),
                "sandbox_runtime": {**info.details, "name": info.name, "version": info.version, "isolation": info.isolation},
                "git": git(["--version"]).stdout.decode().strip(),
                "ssh": subprocess.run(["ssh", "-V"], capture_output=True, text=True).stderr.strip(),
                "gate_tools": {name: eco.analyzer.tool_versions() for name, eco in ECOSYSTEMS.items()},
                "environments": {"stats": dict(self.environments.stats), "builds": list(self.environments.builds)} if self.environments else {}, "gate_set": self.store.gate_set_version(),
                "images": {"agent_cell": self.cell_image, "gate_cell": self.gate_image,
                           "gate_cell_digest": self.runtime.image_digest(self.gate_image),
                           "agent_cell_bom": cell_bom.bom()},
                "merge_identity": self.identity.fingerprint(), "gate_cell_network": "none (loopback only)"}
