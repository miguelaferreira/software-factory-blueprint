"""The factory from a shell: `python -m p20.cli --home <folder> <command>`.

`run` is the scheduler process (0109): one per operator machine, started by the operator or by the launchd agent of
`host/p20/launchd-agent.sh`. It never asks a key for anything. The other commands are the ones an operator types
(0113): `inbox`, `status`, `sync`, `confirm <code>`, `rollback`, `apply-ready`. They talk to the running scheduler
through its control folder and ask the operator's key themselves, once, after the typed code.

A home is a folder with `factory.json`: the operator's id, where the git host's two repositories are, the pinned seed
and root, the key handle and the sandbox runtime. `p20.opsession` writes one per machine for the operator session.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path

from adapters.notifier.macos_notification.adapter import MacOsNotification
from adapters.state.interface import StatePin
from adapters.state.local_bare.adapter import ClonedState
from adapters.work_state.local_bare.adapter import ClonedWork
from factory.ledger import Ledger
from p18 import apply as ap
from p18.active import StateStore
from p18.writer import StateWriter
from p20 import checkpoint as cp, control, selftest, simulate as sim, work
from p20.clock import RealClock
from p20.planner_stub import StubPlanner
from p20.policy import Policy, SelfTestPolicy
from p20.scheduler import Scheduler
from p20.session import OperatorSession
from p20.sync import Machine
from p20.workers import SimWorkers, Task
from p20.workstore import GitWork

CONFIG = "factory.json"
STOP_FILE = "stop"


class Home:
    """One operator machine's folder: its copies of both repositories, its writer key, its ledgers."""

    def __init__(self, folder: Path, role: str):
        self.folder = folder
        self.config = json.loads((folder / CONFIG).read_text())
        c = self.config
        writer = StateWriter(Path(c["writer_keys"])).ensure()
        mirror = folder / "confirmation.git"
        state = ClonedState(mirror, c["state_origin"]) if mirror.is_dir() else ClonedState.clone(c["state_origin"], mirror)
        self.ledger = Ledger(folder / f"ledger-{role}.jsonl")  # a hash chain has one writer: one ledger per process role
        self.flow = ap.Flow(state, writer, StateStore(StatePin(str(mirror), c["state_seed"], c["state_signers"]), folder / f"verified-{role}.json"),
                            self.ledger)
        clone = folder / "work.git"
        repository = ClonedWork(clone, c["work_origin"], c["work_root"]) if clone.is_dir() else ClonedWork.clone(c["work_origin"], clone, c["work_root"])
        self.clock = RealClock()
        self.work = GitWork(repository, writer, lambda: work.Authority.of(self.flow.state(), c["state_signers"]), self.clock)
        self.machine = Machine(folder / "release-ops", c["operator"], self.flow, c["state_origin"], folder / "gate-store", self._self_test)
        policy = json.loads(Path(c["policy"]).read_text()) if c.get("policy") else None
        self.policy = Policy.load(Path(c["policy"])) if policy else Policy.load()

    def _self_test(self, copy: Path, reason: str) -> dict:
        return selftest.run(copy, reason, runtime=self.config.get("runtime", "apple-container"), flow=self.config.get("self_test_flow", selftest.SHORT),
                            cap_s=self.policy.self_test.cap_s)

    def key(self):
        c = self.config
        if c.get("provider") == "test-openssl":  # software keys for a dry run of the session; never in a real operator list
            sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "p18-confirmation-flow" / "tests"))
            from presence_keys import TestKey, TestPresenceKey, _string, APPLICATION, KEY_TYPE  # noqa: F401
            import subprocess
            pem = Path(c["key"])
            der = subprocess.run(["/usr/bin/openssl", "ec", "-in", str(pem), "-pubout", "-outform", "DER"], check=True, capture_output=True).stdout
            counter = folder_counter(pem)
            key = TestKey(pem, _string(KEY_TYPE) + _string(b"nistp256") + _string(der[-65:]) + _string(APPLICATION), counter)
            return _CountingKey(TestPresenceKey(key), pem)
        from adapters.presence.fido2.adapter import Fido2Key
        from adapters.presence.secure_enclave.adapter import SecureEnclaveKey
        return {"secure-enclave": SecureEnclaveKey, "fido2": Fido2Key}[c.get("provider", "secure-enclave")](Path(c["key"]))


def folder_counter(pem: Path) -> int:
    path = pem.with_suffix(".counter")
    return int(path.read_text()) if path.is_file() else 0


class _CountingKey:
    """A dry run's software key keeps its signature counter in a file, as a hardware key keeps it in the device."""

    def __init__(self, inner, pem: Path):
        self.inner, self.pem = inner, pem
        self.name, self.key_type, self.user_verification = inner.name, inner.key_type, inner.user_verification

    def public_key(self) -> str:
        return self.inner.public_key()

    def sign(self, message: bytes, namespace: str) -> str:
        signature = self.inner.sign(message, namespace)
        self.pem.with_suffix(".counter").write_text(str(self.inner.key.counter))
        return signature

    def describe(self) -> dict:
        return self.inner.describe()


def run_scheduler(home: Home, args) -> int:
    """The scheduler process. Stops when `<home>/stop` appears."""
    c = home.config
    profile = sim.Profile("session", float(args.cell_s), args.slots, args.load)
    reopen = None
    if args.cells == "real":
        from p20 import realcells

        def reopen():
            return realcells.session(c.get("runtime", "apple-container"), f"p20-{c['operator']}")
        first = reopen()
        workers = realcells.RealWorkers(first.plane, first.cell_image, home.clock, reopen)
        workers._session = first
    else:
        workers = SimWorkers(home.clock)
    policy = home.policy.with_(slots=args.slots, cell_wall_clock_s=max(600, int(args.cell_s * 6)),
                               self_test=SelfTestPolicy(after_switch=True, nightly_at_s=None, on_empty_queue=False))
    channels = [MacOsNotification()] if c.get("notify", True) else []
    scheduler = Scheduler(c["operator"], c.get("machine", c["operator"]), policy, home.clock, workers, home.work, ops=home.machine,
                          planner=StubPlanner(), ledger=home.ledger, local_channels=channels, detect_sleep=True)
    server = control.FileServer(scheduler, home.folder / "control")
    rng = random.Random(f"p20-{c['operator']}")
    stop, n = home.folder / STOP_FILE, 0
    stop.unlink(missing_ok=True)
    next_task = time.time() + 5
    print(f"scheduler for {c['operator']} running; `touch {stop}` stops it", flush=True)
    try:
        while not stop.exists():
            try:
                if args.load > 0 and time.time() >= next_task:
                    n += 1
                    next_task = time.time() + rng.expovariate(profile.load * profile.slots / profile.mean_service_s)
                    scheduler.submit([Task(f"{c['operator']}-t{n}", cell_s=rng.lognormvariate(math.log(profile.median_cell_s), profile.sigma),
                                           gate_s=profile.gate_s, arrived=time.time())])
                server.poll()
                scheduler.tick()
            except Exception as exc:  # noqa: BLE001 - one bad tick (a host that could not be reached, a lost race) does not end the process
                print(f"tick failed: {type(exc).__name__}: {str(exc)[:300]}", flush=True)
            time.sleep(1.0)
    finally:
        if hasattr(workers, "close"):
            workers.close()
        session = getattr(workers, "_session", None)
        if session is not None and workers.plane is not None:
            session.close()
        summary = {"done": len(scheduler.done), "searches": [{"reason": s.reason, "strategy": s.strategy.name, "outcome": s.outcome,
                                                              "wait_s": round(s.wait_s, 1), "idle_slot_s": round(s.idle_slot_s, 1)} for s in scheduler.searches],
                   "slept": scheduler.slept, "self_tests": scheduler.self_tests}
        (home.folder / "scheduler-summary.json").write_text(json.dumps(summary, indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="factory")
    parser.add_argument("--home", type=Path, required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="the scheduler process")
    run.add_argument("--cells", choices=("sim", "real"), default="sim")
    run.add_argument("--slots", type=int, default=2)
    run.add_argument("--cell-s", type=float, default=60.0)
    run.add_argument("--load", type=float, default=0.5, help="offered work as a share of what the slots can do; 0 for none")
    sub.add_parser("confirm").add_argument("code")
    for name in ("inbox", "status", "sync", "rollback", "apply-ready"):
        sub.add_parser(name)
    parser.add_argument("--strategy", choices=sorted(cp.STRATEGIES), default=cp.DRAIN)
    args = parser.parse_args(argv)
    if args.command == "run":
        return run_scheduler(Home(args.home, "scheduler"), args)
    home = Home(args.home, "command")
    session = OperatorSession(home.machine, control.FileClient(args.home / "control"), None, args.home / "signing", strategy=args.strategy)
    started, result = time.time(), {}
    if args.command == "inbox":
        session.inbox(home.work.read())
    elif args.command == "status":
        print(json.dumps(session.control.status() | {"release": home.machine.release(), "behind": home.machine.behind()}, indent=1))
    elif args.command == "sync":
        result = session.sync()
    elif args.command == "rollback":
        result = session.roll_back()
    elif args.command == "apply-ready":
        result = {"applied": session.apply_ready()}
    elif args.command == "confirm":
        session.key = home.key()
        result = session.confirm(args.code)
    if result:  # what M3 and M6 are read from: one line per command an operator ran
        line = {"command": args.command, "started": started, "wall_s": round(time.time() - started, 1), "timings": session.timings,
                "result": {k: v for k, v in result.items() if k not in ("request", "timings")}, "machine_timings": home.machine.timings}
        with (args.home / "commands.jsonl").open("a") as out:
            out.write(json.dumps(line) + "\n")
        print("RESULT " + json.dumps(line["result"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
