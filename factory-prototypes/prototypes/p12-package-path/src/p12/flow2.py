"""The typed request (F2, Z1; 0142): an agent names a package and a range, and Z1 does everything else.

The rules judge the direct name; the ecosystem's own resolver runs in a build cell that reaches only the mirror; every
entry of the lock it wrote must hold a verdict; the lock is validated as G0 does it; the environment is built from it;
and what is new goes into the running cell's copy. An answer carries a name, a version and a code, never package text.
"""

from __future__ import annotations

import shutil
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from adapters.environment.interface import BUILD_INPUT, BUILD_OUTPUT, EnvironmentBuilder
from adapters.sandbox.interface import Mount
from factory import events as ev
from factory.netsvc import RunBinding
from p12.approvals import Approvals, card, cut
from p12.assemble import LiveCopy
from p12.gatecheck import CatalogueCheck
from p12.mirror import CAP_TYPED, MESSAGES, Asker, Mirror
from p14 import gatecell
from p15.envs import BuildFailed, Environments

RESOLVE_TIMEOUT_S = 300
TASK_TYPE = "dependency-update"  # the only task type whose candidates may change a lock (0044)
FIELDS = {"kind", "ecosystem", "name", "range", "need", "instead"}


@dataclass
class Work:
    """One run's repository as Z1 holds it: the lock and manifest here are the ones the candidate gets."""
    repository: str
    builder: EnvironmentBuilder
    lock: str
    manifest: str
    copy: LiveCopy
    task: str = ""
    task_type: str = TASK_TYPE
    run: str = ""  # bound by the first request; one agent cell runs at a time
    parked: bool = False
    added: list[str] = field(default_factory=list)
    changed: bool = False


class TypedFlow:
    def __init__(self, mirror: Mirror, environments: Environments, approvals: Approvals, log: Callable[..., None] = lambda kind, **data: None,
                 factory_names: Callable[[str], frozenset[str]] = lambda ecosystem: frozenset(), cap: int = CAP_TYPED):
        self.mirror, self.environments, self.approvals, self.log = mirror, environments, approvals, log
        self.factory_names, self.cap = factory_names, cap
        self.work: Work | None = None
        self._one = threading.Lock()

    def begin(self, work: Work) -> None:
        self.work = work

    def request(self, body: dict, binding: RunBinding) -> tuple[int, dict]:
        with self._one:
            work = self.work
            if work is None or work.run not in ("", binding.run) or work.task_type != TASK_TYPE:
                return 404, {"refusal": ev.REFUSAL_NOT_IN_CATALOG}
            work.run = binding.run
            ecosystem, name, wanted, need, instead = (body.get(k, "") for k in ("ecosystem", "name", "range", "need", "instead"))
            if set(body) - FIELDS or not all(isinstance(v, str) for v in (ecosystem, name, wanted, need, instead)) or ecosystem != work.builder.registry:
                return 400, {"refusal": ev.REFUSAL_BAD_REQUEST}
            answer = self._answer(work, name, wanted, need, instead)
            if answer.get("code") != ev.CODE_NEED_NOT_STATED and need.strip():
                self.approvals.keep_need({"run": binding.run, "task": work.task, "ecosystem": ecosystem, "name": cut(name), "version": answer.get("version", ""),
                                          "status": answer["status"], "code": answer.get("code", "")}, need, instead)
            self.log(ev.KIND_PACKAGE_REQUEST, run=binding.run, ecosystem=ecosystem, name=name[:80], status=answer["status"],
                     code=answer.get("code", ""))
            return 200, answer

    def _refused(self, code: str, alternative: str = "", version: str = "") -> dict:
        found = {"status": ev.REFUSED, "code": code, "message": MESSAGES[code]}
        return found | ({"alternative": alternative} if alternative else {}) | ({"version": version} if version else {})

    def _answer(self, work: Work, name: str, wanted: str, need: str, instead: str) -> dict:
        if work.parked:
            return {"status": ev.PENDING, "code": ev.CODE_TASK_PARKED, "message": MESSAGES[ev.CODE_TASK_PARKED]}
        form, ecosystem = self.mirror.formats[work.builder.registry], work.builder.registry
        name = form.normalise(name)
        if not work.builder.range_ok(wanted):
            return self._refused(ev.CODE_RANGE_NOT_VALID)
        has = work.builder.packages(work.lock)
        if name not in has and not (need.strip() and instead.strip()):
            return self._refused(ev.CODE_NEED_NOT_STATED)
        found = self.mirror.decide(ecosystem, name, wanted, Asker(work.run, self.cap), name in has, name in self.factory_names(ecosystem))
        if found.status == ev.REFUSED:
            return self._refused(found.code, found.alternative, found.version)
        if found.status == ev.PENDING:
            work.parked = True
            facts, similar = self.mirror.facts(ecosystem, name)
            self.approvals.ask(card(facts, found.version, similar, self.mirror.clock(), work.run, work.task, f"{need} Not written here: {instead}"))
            return {"status": ev.PENDING, "code": found.code, "message": MESSAGES[found.code] + "; stop here"}
        return self._admitted(work, name, wanted or self._default_range(ecosystem, found.version))

    @staticmethod
    def _default_range(ecosystem: str, version: str) -> str:
        return f"^{version}" if ecosystem == "npm" else f"=={version}"

    def _admitted(self, work: Work, name: str, wanted: str) -> dict:
        try:
            lock, manifest = self._resolve(work, name, wanted)
        except (BuildFailed, ValueError):
            return self._refused(ev.CODE_RESOLUTION_FAILED)
        problems = work.builder.validate(lock, manifest, None) or CatalogueCheck.of(self.mirror).check(work.builder, lock)
        version = work.builder.packages(lock).get(name, "")
        if problems or not version:
            self.log(ev.KIND_PACKAGE_REFUSED, run=work.run, ecosystem=work.builder.registry, name=name, refusal=ev.CODE_RESOLUTION_FAILED,
                     because=sorted({code for code, _ in problems}))
            return self._refused(ev.CODE_RESOLUTION_FAILED)
        try:
            environment = self.environments.resolve(work.repository, work.builder, lock, manifest)
        except BuildFailed:
            return self._refused(ev.CODE_RESOLUTION_FAILED)
        later = work.copy.grow(environment)
        work.lock, work.manifest, work.changed = lock, manifest, True
        work.added.append(name)
        text = "installed and written to the lock; the factory adds the lock to your change"
        if name in later:
            text = "written to the lock; this cell keeps the version it has, the next one gets the new version"
        return {"status": ev.ADMITTED, "name": name, "version": version, "message": text}

    def _resolve(self, work: Work, name: str, wanted: str) -> tuple[str, str]:
        folder = Path(tempfile.mkdtemp(prefix="p12-resolve-"))
        try:
            (folder / "in").mkdir()
            (folder / "out").mkdir()
            for file_name, data in work.builder.resolve_inputs(work.lock, work.manifest, name, wanted).items():
                (folder / "in" / file_name).write_bytes(data)
            with self.environments.edge.open(f"resolve-{work.repository}") as route:
                run = gatecell.run_job(self.environments.runtime, self.environments.image,
                                       {"build": True, "steps": work.builder.resolve_steps(route.mirror), "list_modules": False},
                                       gate="resolve", network=route.network, timeout_s=RESOLVE_TIMEOUT_S,
                                       mounts=[Mount(str(folder / "in"), BUILD_INPUT, read_only=True),
                                               Mount(str(folder / "out"), BUILD_OUTPUT, read_only=False)])
            if run.error or any(s["exit_code"] for s in run.steps):
                raise BuildFailed(run.error or run.steps[-1]["output"][-600:])
            return work.builder.resolved(folder / "out", work.lock, work.manifest, name, wanted)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
