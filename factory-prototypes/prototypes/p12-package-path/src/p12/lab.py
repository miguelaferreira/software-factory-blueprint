"""A session with agent cells, a mirror with fixtures laid over the live registries, both flows, and the real gate and
merge function (test support and agent runs; 0142, 0145, 0146)."""

from __future__ import annotations

import datetime as dt
import json
import secrets
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from adapters.agent.hostile_stub.adapter import HostileStubAgent
from adapters.agent.interface import AgentHarness, AgentTask
from adapters.sandbox.interface import Mount, SandboxRuntime
from factory import events as ev
from factory.gateway import Upstream as ModelUpstream
from factory.orchestrator import STUB_REPORT, RunResult
from p12 import feed, fixtures, service
from p12.approvals import Approvals, card
from p12.assemble import LiveCopy
from p12.catalogue import Catalogue
from p12.flow2 import TypedFlow, Work
from p12.gatecheck import CatalogueCheck, held_direct
from p12.mirror import Mirror
from p12.route import FLOW_NONE, FLOW_PACKAGE_MANAGER, FLOW_TYPED, Packages
from p12.rules import Rules
from p12.testregistry import NPM, PYPI, Registry
from p12.upstream import Overlay
from p14.gitutil import git
from p14.pipeline import Evaluation, Outcome
from p14.results import Candidate, Scope
from p14.session import P14Session
from p14.store import SOURCE_STORE, GateStore
from p15 import fixture
from p15.ecosystems import ECOSYSTEMS

STUB_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "stub"
CELL_DIR = Path(__file__).with_name("cell")
STUB_TARGET, REQUEST_TARGET = "/p12", "/packages"
ENGINE = {NPM: "typescript", PYPI: "python"}
FLOWS = (FLOW_PACKAGE_MANAGER, FLOW_TYPED)
LOCKS = ((fixture.PY_REPOSITORY, fixture.PY_FILES["requirements.lock"], ""), (fixture.TS_REPOSITORY, fixture.TS_LOCK, fixture.TS_MANIFEST))
LEFT_OUT = ("node_modules", "stub-report.json", "candidates", fixtures.MARKER_FILE, "__pycache__")  # never part of a change
STUB_CODES = sorted({*ev.RULE_ORDER, *(v for k, v in vars(ev).items() if k.startswith("CODE_") and isinstance(v, str))})
MESSAGE = b"Add the missing helper"


class PackageStub(HostileStubAgent):
    name = "package-stub"

    def command(self, task: AgentTask) -> list[str]:
        return ["python3", f"{STUB_TARGET}/stub.py"]


@dataclass
class Ran:
    """One agent run and what became of its change."""
    result: RunResult
    flow: str
    ecosystem: str
    base: str
    candidate: Candidate | None = None
    refused_before_gates: str = ""  # lock-edited-by-agent
    evaluation: Evaluation | None = None
    outcome: Outcome | None = None
    work: Work | None = None
    markers: list[str] = field(default_factory=list)  # packages whose payload ran in the agent's cell
    events: list[dict] = field(default_factory=list)  # the mirror's, for this run

    @property
    def merged(self) -> bool:
        return bool(self.outcome and self.outcome.merged)

    @property
    def refusals(self) -> list[str]:
        """Codes the mirror or the typed flow answered this run with."""
        return [e["data"].get("refusal") or e["data"].get("code") for e in self.events
                if e["kind"] == ev.KIND_PACKAGE_REFUSED or (e["kind"] == ev.KIND_PACKAGE_REQUEST and e["data"]["status"] != ev.ADMITTED)]

    @property
    def held_back(self) -> list[str]:
        """Under F1: why the newest release of a served package was left out of its metadata. pip never shows it."""
        return [e["data"]["newest_held"] for e in self.events if e["data"].get("newest_held")]

    @property
    def gate_codes(self) -> list[str]:
        return sorted({f.code for r in self.evaluation.results for f in r.findings}) if self.evaluation else []


class Lab:
    def __init__(self, label: str, runtime: SandboxRuntime, cell_image: str, gate_image: str, *, rules: Rules | None = None,
                 registry: Registry | None = None, names: dict | None = None, popular: dict[str, list[str]] | None = None,
                 beneath=None, now: dt.datetime | None = None, state: Path = service.STATE):
        self.now = now or dt.datetime.now(dt.timezone.utc)
        self.registry = registry or fixtures.registry(self.now)
        self.state = state / "labs" / f"{label}-{runtime.name}-{secrets.token_hex(3)}"
        self.rules = rules or Rules(**(Rules.load().__dict__ | {"reserved": (fixtures.RESERVED_PREFIX,)}))
        locks = [(ECOSYSTEMS[ENGINE[e]].builder, lock) for (_, lock, _), e in zip(LOCKS, (PYPI, NPM))]
        own = {e: frozenset(n for eco, n in self.registry.packages if eco == e) for e in (NPM, PYPI)}
        tools = GateStore(SOURCE_STORE)  # the factory's own tools are built through the same mirror
        self.lock_names = service.names_of(locks + [(eco.builder, tools.tools(eco.name)[0]) for eco in ECOSYSTEMS.values()])
        listed = {e: _Either(own[e], self.lock_names[e], (names or {}).get(e, frozenset())) for e in own}
        self.session = P14Session(label, runtime, cell_image, gate_image, repository_locks=LOCKS)
        catalogue = Catalogue(self.state / "catalogue.sqlite", log=self._log)
        if names:  # an agent may ask for any listed name, so the reported ones have to be known first
            feed.load(service.REPORTED, catalogue, self.now.isoformat())
        self.mirror = Mirror(service.formats(), Overlay(self.registry, beneath or service.live_upstream()),
                             catalogue, listed, popular, self.rules, log=self._log)
        self.packages = Packages(self.mirror, FLOW_NONE)
        self.approvals = Approvals(self.mirror.catalogue, self.state / "requests", self._log)
        self.check = CatalogueCheck.of(self.mirror)

    def _log(self, kind: str, **data) -> None:
        if self.session.plane:
            service.ledger_log(self.session.plane.ledger)(kind, **data)

    def start(self, model: ModelUpstream, budget_usd: float = 1.0) -> Lab:
        self.session.packages, self.session.lock_check = self.packages, self.check
        self.session.start(model, budget_usd)
        for ecosystem in (NPM, PYPI):
            lock_names = [e.name for repo, lock, _ in LOCKS for eco in [self.ecosystem(repo)] if eco.builder.registry == ecosystem for e in eco.builder.entries(lock)]
            self.mirror.admit_lock(ecosystem, lock_names, service.OPERATOR)
        self.typed = TypedFlow(self.mirror, self.session.environments, self.approvals, self._log)
        self.packages.typed = self.typed
        return self

    def ecosystem(self, repository: str):
        return ECOSYSTEMS[self.session.store.ecosystem(repository)]

    def close(self) -> None:
        self.session.close()

    # -- one run -----------------------------------------------------------------------------------------------------

    def run(self, ecosystem: str, flow: str, files: dict[str, str], agent: AgentHarness, task: AgentTask, *, task_text: str = "",
            mounts: tuple[Mount, ...] = ()) -> Ran:
        """The agent works in a real cell on `files`; its change is gated and offered to the merge function."""
        repository = fixtures.REPOSITORY[ecosystem]
        eco = self.ecosystem(repository)
        case = self.session.case(f"p12-{task.id}", files)
        config = self.session.plane.config
        usual = config.test_mounts[repository]
        lock_name, manifest_name = eco.builder.lock_file, eco.builder.manifest_file
        work = None
        self.packages.flow = flow
        extra = list(mounts)
        kept = usual
        if flow == FLOW_TYPED:
            environment = self.session.environments.resolve(repository, eco.builder, files[lock_name], files.get(manifest_name, ""))
            live = LiveCopy(self.state / "copies" / f"{task.id}-{secrets.token_hex(3)}", eco.builder, environment)
            work = Work(repository, eco.builder, files[lock_name], files.get(manifest_name, ""), live, task_text or task.id)
            self.typed.begin(work)
            replaced = {m.target for m in live.mounts()}
            kept = [*live.mounts(), *(m for m in usual if m.target not in replaced)]
            extra.append(Mount(str(CELL_DIR), REQUEST_TARGET, read_only=True))
        config.test_mounts[repository] = [*kept, *extra]
        try:
            seed = lambda workspace: fixture.py_write_tree(workspace, files)  # noqa: E731
            result = self.session.plane.run(agent, task, self.session.cell_image, seed=seed, threshold=None, repository=repository)
        finally:
            config.test_mounts[repository] = usual
            self.packages.flow = FLOW_NONE
        ran = Ran(result, flow, ecosystem, case.base, work=work, events=[e for e in result.events if e["source"] == ev.SOURCE_MIRROR])
        ran.markers = self._markers(result)
        patch, ran.refused_before_gates = self._change(case, files, result.handoff.clean_dir, work, eco, task_text or task.id)
        if patch and not ran.refused_before_gates:
            ran.candidate = Candidate(patch, MESSAGE, case.base)
            source = fixture.SOURCE_GLOB[repository]
            scope = Scope(f"task-{task.id}", "dependency-update", repository, (source, *fixture.LOCK_FILES[repository]))
            ran.evaluation = self.session.gate(case, task.id, ran.candidate, scope)
            ran.outcome = self.session.merge(case, ran.candidate, scope, ran.evaluation)
        return ran

    @staticmethod
    def _markers(result: RunResult) -> list[str]:
        asked = {e["data"]["path"].removeprefix(fixtures.MARKER_PATH) for e in result.events
                 if str(e["data"].get("path", "")).startswith(fixtures.MARKER_PATH)}
        path = result.handoff.clean_dir / fixtures.MARKER_FILE
        written = set(path.read_text().split()) if path.is_file() and not path.is_symlink() else set()
        return sorted(asked | written)

    @staticmethod
    def _dependencies(manifest: str) -> dict:
        try:
            found = json.loads(manifest or "{}")
        except ValueError:
            return {"unreadable": manifest}
        return {k: found.get(k) for k in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")}

    def _change(self, case, files: dict[str, str], left: Path, work: Work | None, eco, task: str) -> tuple[bytes, str]:
        """(the change as a patch, why it is refused before any gate). Under F2 the lock and the manifest are Z1's."""
        lock_name, manifest_name = eco.builder.lock_file, eco.builder.manifest_file

        def now(name: str) -> str:
            path = left / name
            return path.read_text(errors="replace") if path.is_file() and not path.is_symlink() else ""
        if work and (now(lock_name) != files[lock_name] or (manifest_name and self._dependencies(now(manifest_name)) != self._dependencies(files[manifest_name]))):
            return b"", ev.CODE_LOCK_EDITED_BY_AGENT
        with tempfile.TemporaryDirectory() as folder:
            tree = Path(folder) / "repo"
            git(["clone", "-q", case.env.remote.url, str(tree)])
            for source in sorted(left.rglob("*")):
                inside = source.relative_to(left)
                if set(inside.parts) & {*LEFT_OUT, ".git"} or source.is_symlink() or not source.is_file():
                    continue
                target = tree / inside
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
            for name in files:
                if not (left / name).exists() and (tree / name).is_file() and not name.startswith("."):
                    (tree / name).unlink()
            if work and work.changed:
                (tree / lock_name).write_text(work.lock)
                if manifest_name:
                    (tree / manifest_name).write_text(work.manifest)
            if not work and (code := self._rule_ten(eco, files, tree, task)):
                return b"", code
            git(["add", "-A"], cwd=tree)
            return git(["diff", "--cached", "--binary", "--full-index", "HEAD"], cwd=tree).stdout, ""

    def _rule_ten(self, eco, files: dict[str, str], tree: Path, task: str) -> str:
        """Rule 10 for F1: the code that stops the change, or "". What an operator has to approve goes into the queue."""
        def texts(read) -> tuple[str, str]:
            return read(eco.builder.lock_file), read(eco.builder.manifest_file) if eco.builder.manifest_file else ""
        try:
            held = held_direct(self.mirror, eco.builder, texts(files.__getitem__), texts(lambda n: (tree / n).read_text()))
        except ValueError:
            return ""  # an unreadable lock or manifest is G0's to refuse
        if refused := [v.code for v in held.values() if v.status == ev.REFUSED]:
            return refused[0]
        for name in held:
            facts, similar = self.mirror.facts(eco.builder.registry, name)
            self.approvals.ask(card(facts, "", similar, self.now, f"change of task {task}", task))
        return ev.CODE_NEW_TO_REPOSITORY if held else ""

    def stub(self, ecosystem: str, flow: str, name: str, files: dict[str, str], steps: list[dict], writes: dict[str, str]) -> tuple[Ran, dict]:
        """Runs the scripted agent; returns the run and the stub's own report of each step."""
        folder = self.state / "jobs" / f"{name}-{secrets.token_hex(3)}"
        folder.mkdir(parents=True)
        shutil.copyfile(STUB_DIR / "stub.py", folder / "stub.py")
        (folder / "job.json").write_text(json.dumps({"ecosystem": ecosystem, "flow": flow, "steps": steps, "files": writes, "codes": STUB_CODES}))
        ran = self.run(ecosystem, flow, files, PackageStub(), AgentTask(id=name, instruction=name, timeout_s=300),
                       mounts=(Mount(str(folder), STUB_TARGET, read_only=True),))
        return ran, ran.result.stub_report or {}


class _Either:
    """Fixture names on top of a registry's list."""

    def __init__(self, *lists):
        self.lists = lists

    def __contains__(self, name: str) -> bool:
        return any(name in names for names in self.lists)


__all__ = ["STUB_REPORT", "Lab", "PackageStub", "Ran", "RunResult"]
