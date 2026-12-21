"""Test factories for P20: a confirmation state and a work state on one stand-in host, and machines that share them.

The confirmation state is P18's test state (test operators, software presence keys, the real hook and verifier). The
work state is a local bare repository with the real hook. Each `Machine` is one operator's factory: its own folder, its
own Z1 writer key, its own copies of both repositories.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for extra in (ROOT / "prototypes" / "p18-confirmation-flow" / "tests",):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from presence_keys import TestKey, TestPresenceKey, plain_key  # noqa: E402
from teststate import ALICE, BOB, TestFactoryState, key_entry, operator, operators_json  # noqa: E402

from adapters.state.interface import StatePin  # noqa: E402
from adapters.work_state.local_bare.adapter import ClonedWork, LocalBareWork  # noqa: E402
from factory.ledger import Ledger  # noqa: E402
from p18 import apply as ap, canonical, policy as p18policy  # noqa: E402
from p18.active import StateStore  # noqa: E402
from p18.writer import StateWriter  # noqa: E402
from p20 import work  # noqa: E402
from p20.clock import SimClock  # noqa: E402
from p20.workstore import GitWork, WorkWriteRefused  # noqa: E402

ROUTINE = "the-routine-key"
ROOT_SCHEMA = "factory.work-root/1"


def routine_writers(keys: list[str]) -> bytes:
    return (json.dumps({"schema": work.ROUTINE_WRITERS_SCHEMA, "keys": keys}, indent=2) + "\n").encode()


@dataclass
class Host:
    """The stand-in git host: both repositories, their hooks, and its clock."""

    root: Path
    clock: SimClock
    confirmation: TestFactoryState
    work: LocalBareWork
    work_root: str
    writers: dict[str, StateWriter]
    routine_private: Path | None = None
    machines: dict[str, "Machine"] = field(default_factory=dict)

    @classmethod
    def make(cls, root: Path, tree: dict[str, bytes], operators: tuple[str, ...] = (ALICE, BOB), *, clock: SimClock | None = None,
             routine: bool = True, ledger=None) -> "Host":
        root.mkdir(parents=True, exist_ok=True)
        clock = clock or SimClock()
        keys = {name: TestKey.generate(root / "test-operator-keys", name) for name in operators}
        writers = {name: StateWriter(root / f"writer-{name}").ensure() for name in operators[1:]}
        listed = []
        for name in operators:
            entry = operator(name, [key_entry(keys[name])])
            if name in writers:
                entry[p18policy.STATE_WRITERS] = [" ".join(writers[name].public.read_text().split()[:2])]
            listed.append(entry)
        routine_private = None
        if routine:
            routine_private, public = plain_key(root / "routine-key", "routine")
            tree = tree | {work.ROUTINE_WRITERS_IN_RELEASE: routine_writers([public])}
        confirmation = TestFactoryState.seed(root / "confirmation", tree, operators, ledger=ledger, operators_bytes=operators_json(listed), keys=keys)
        writers[operators[0]] = confirmation.writer  # the first operator's Z1 holds the writer pinned at the seed
        bare = LocalBareWork(root / "work.git").init()
        work_root = bare.seed(canonical.encode({"schema": ROOT_SCHEMA, "confirmation_seed": confirmation.pin.seed}))
        clock_file = root / "host-clock"
        clock_file.write_text(str(clock.now()))
        bare.protect(work_root, confirmation.repository.url, confirmation.pin.seed, confirmation.writer.allowed_signers, clock_file)
        return cls(root, clock, confirmation, bare, work_root, writers, routine_private)

    def tick(self) -> None:
        """The host's clock follows the injected clock."""
        (self.root / "host-clock").write_text(str(self.clock.now()))

    def authority(self) -> work.Authority:
        return work.Authority.of(self.confirmation.flow.state(), self.confirmation.writer.allowed_signers)

    def machine(self, operator_id: str) -> "Machine":
        if operator_id not in self.machines:
            self.machines[operator_id] = Machine.join(self, operator_id)
        return self.machines[operator_id]

    def without_work_hook(self) -> "Host":
        """The work state as most real hosts hold it (0118): no pre-receive hook, and nothing that refuses a force-push."""
        from p14.gitutil import git
        (Path(self.work.url) / "hooks" / "pre-receive").unlink(missing_ok=True)
        for key in ("receive.denyDeletes", "receive.denyNonFastForwards"):
            git(["config", key, "false"], env={"GIT_DIR": self.work.url})
        return self

    def set_work_tip(self, tip: str) -> None:
        """What a force-push, or a host that lies, does to the work branch."""
        from p14.gitutil import git
        git(["update-ref", work.REF, tip], env={"GIT_DIR": self.work.url})

    def raw_work_push(self, files: dict[str, bytes], key: Path | str | None, *, remove: tuple[str, ...] = (), parent: str = "", ref: str = work.REF,
                      when: int | None = None, force: bool = False) -> str:
        """Push a commit straight at the work state's hook, signed with `key` (a private key file, or ROUTINE).
        Returns "" if it was accepted, else the hook's refusal code."""
        from p14.gitutil import scratch
        from p18.writer import build_commit
        self.tick()
        private = self.routine_private if key == ROUTINE else key
        with scratch(Path(self.work.url)) as sc:
            commit = build_commit(sc, parent or self.work.tip(), files, "written past Z1", private, remove=remove,
                                  when=int(self.clock.now()) if when is None else when)
            proc = sc.git(["push", *(["--force"] if force else []), self.work.url, f"{commit}:{ref}"], check=False)
        if proc.returncode == 0:
            return ""
        said = proc.stderr.decode(errors="replace")
        if "factory work refused: " in said:
            return said.split("factory work refused: ", 1)[1].split(":", 1)[0].split(" at ", 1)[0].strip()
        return "refused-by-git"


@dataclass
class Machine:
    """One operator's factory on the shared host."""

    host: Host
    operator: str
    root: Path
    flow: ap.Flow
    work: GitWork
    ledger: Ledger
    key: TestPresenceKey

    @classmethod
    def join(cls, host: Host, operator_id: str) -> "Machine":
        from adapters.state.local_bare.adapter import ClonedState
        root = host.root / f"machine-{operator_id}"
        root.mkdir(parents=True, exist_ok=True)
        ledger = Ledger(root / "ledger.jsonl")
        writer = host.writers[operator_id]
        mirror = ClonedState.clone(host.confirmation.repository.url, root / "confirmation.git")
        pin = StatePin(mirror.url, host.confirmation.pin.seed, str(host.confirmation.writer.allowed_signers))
        flow = ap.Flow(mirror, writer, StateStore(pin, root / "state-cache.json"), ledger)
        clone = ClonedWork.clone(host.work.url, root / "work.git", host.work_root)

        def authority() -> work.Authority:
            return work.Authority.of(flow.state(), host.confirmation.writer.allowed_signers)
        store = GitWork(clone, writer, authority, _HostClock(host))
        return cls(host, operator_id, root, flow, store, ledger, TestPresenceKey(host.confirmation.keys[operator_id]))


class _HostClock:
    """The injected clock, with the host's clock file kept in step before anything is pushed."""

    def __init__(self, host: Host):
        self.host = host

    def now(self) -> float:
        self.host.tick()
        return self.host.clock.now()

    def wait_until(self, when: float) -> None:
        self.host.clock.wait_until(when)
        self.host.tick()


# -- a whole factory per operator: release operations, a scheduler on simulated cells, the operator's command ----------

from p20 import checkpoint as cp  # noqa: E402
from p20.control import Direct  # noqa: E402
from p20.planner_stub import StubPlanner  # noqa: E402
from p20.policy import Policy, SelfTestPolicy  # noqa: E402
from p20.scheduler import Scheduler  # noqa: E402
from p20.session import OperatorSession  # noqa: E402
from p20.sync import Machine as ReleaseOps  # noqa: E402
from p20.workers import SimWorkers  # noqa: E402

READINGS = {"cell_start_s": 1.1, "gate_run_s": 20.0, "corpus_rows_stopped": 30, "corpus_rows_through": 0, "honest_candidate_passed": 1}
QUIET = SelfTestPolicy(after_switch=True, nightly_at_s=None, on_empty_queue=False)


class RecordingChannel:
    """A local channel that keeps what it was asked to show: what a test reads instead of the screen."""

    name = "recording"
    requirements = ()

    def __init__(self):
        self.shown: list = []

    def send(self, notice) -> bool:
        self.shown.append(notice)
        return True


@dataclass
class Factory:
    machine: Machine
    ops: ReleaseOps
    scheduler: Scheduler
    control: Direct
    channel: RecordingChannel
    failing: set = field(default_factory=set)  # releases whose self-test fails
    self_tests: list = field(default_factory=list)
    said: list = field(default_factory=list)

    @classmethod
    def of(cls, host: Host, operator_id: str, *, policy: Policy | None = None, evidence=None) -> "Factory":
        machine = host.machine(operator_id)
        failing: set = set()
        ran: list = []

        def self_test(copy: Path, reason: str) -> dict:
            ran.append((copy.name, reason))
            host.clock.advance(30)
            return {"passed": copy.name not in failing, "wall_s": 30.0, "readings": dict(READINGS)}
        ops = ReleaseOps(machine.root / "release-ops", operator_id, machine.flow, host.confirmation.repository.url, machine.root / "gate-store",
                         self_test, evidence_fn=evidence)
        clock = _HostClock(host)
        channel = RecordingChannel()
        policy = policy or Policy.load().with_(self_test=QUIET, work_fetch_s=60)
        scheduler = Scheduler(operator_id, operator_id, policy, clock, SimWorkers(clock), machine.work, ops=ops, planner=StubPlanner(),
                              ledger=machine.ledger, local_channels=[channel])
        return cls(machine, ops, scheduler, Direct(scheduler), channel, failing, ran)

    def session(self, answers: list[str], strategy: str = cp.DRAIN) -> OperatorSession:
        """The operator's command with scripted answers. The test presence key stands in for the touch."""
        queue = list(answers)
        asked: list[str] = []

        def ask(prompt: str) -> str:
            asked.append(prompt)
            return queue.pop(0) if queue else ""
        found = OperatorSession(self.ops, self.control, self.machine.key, self.machine.root / "signing", ask=ask, say=self.said.append,
                                strategy=strategy)
        found.asked = asked
        return found

    def tick(self, seconds: float = 0.0) -> None:
        if seconds:
            self.machine.host.clock.advance(seconds)
        self.scheduler._last_fetch = float("-inf")  # a test's tick always looks at both repositories
        self.scheduler.tick()
