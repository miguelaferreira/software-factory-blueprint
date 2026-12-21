"""The operator session (P20, "Operator steps"): two factories on the real clock, one from a fresh clone, sharing
state through a local stand-in host; prompts of mixed kinds, two pulls, a release refused by a failed self-test, three
requests that need two signatures, and a request left pending while the Mac sleeps.

  python -m p20.opsession prepare --operator <id> --key <handle> --second-key <handle>
  python -m p20.opsession run --session <folder>
  python -m p20.opsession report --session <folder>

`prepare` builds the session's own state (a scratch confirmation state seeded with both keys, a work state, a fresh
clone of this repository at this commit for the second factory) and touches no key. `run` starts both schedulers and
walks through the steps: it says what was set up and what to wait for, and the operator types the factory's commands
themselves (`factory confirm <code>`, `factory sync`; prefix `B:` for the second factory). Every signature is a real
touch. `report` writes the signed records for M3 to M6 from what the session left.

`--test-keys` replaces the two presence keys with software keys and `--script` feeds the commands and answers from a
file: a rehearsal of the driver, which the record says it is. Nothing it gives counts as an operator's measurement.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

from adapters.state.local_bare.adapter import LocalBareState
from adapters.work_state.local_bare.adapter import LocalBareWork
from p14.store import ROOT
from p18 import apply as ap, build, canonical, policy as p18policy, request as rq, seed
from p18.writer import StateWriter
from p20 import records

RED_ZONES = ROOT / "prototypes" / "p18-confirmation-flow" / "state-seed" / "red-zones.json"
SECOND = "second"
STAND_IN_NOTE = "the replay evidence in this session is a stand-in the session recorded, not a run of the corpus"
REMINDERS_S = [120, 180]
SLEEP_MIN_S = 150
VERIFIER = "runner/prototypes/p18-confirmation-flow/src/p18/verifier.py"
COUNTER_CHECK = "if key.counter == policy.COUNTER_MONOTONIC and signature.counter <= counters.get(key.fingerprint, -1):"


def say(text: str = "") -> None:
    print(text, flush=True)


def sh(argv: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(argv, check=True, capture_output=True, text=True, **kw)


# -- prepare ----------------------------------------------------------------------------------------------------------------

def _public(handle: Path, test: bool) -> str:
    if test:
        sys.path.insert(0, str(ROOT / "prototypes" / "p18-confirmation-flow" / "tests"))
        from presence_keys import TestKey
        return TestKey.generate(handle.parent, handle.stem).public_key
    return " ".join(Path(f"{handle}.pub").read_text().split()[:2])


def prepare(operator: str, key: Path, second_key: Path, test_keys: bool, where: Path | None = None) -> Path:
    session = where or ROOT / ".factory" / "p20" / f"session-{time.strftime('%Y%m%dT%H%M%S')}"
    session.mkdir(parents=True)
    state = sh(["git", "status", "--porcelain"], cwd=ROOT.parent).stdout.strip()
    if state and not test_keys:
        raise SystemExit("the checkout has uncommitted changes: the second factory is a fresh clone of the committed branch. Commit first.")
    branch = sh(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT.parent).stdout.strip()
    say(f"A fresh clone of this repository at {branch}, for the second factory ...")
    sh(["git", "clone", "-q", "--branch", branch, str(ROOT.parent), str(session / "clone")])
    clone = session / "clone" / ROOT.name
    if state:  # a rehearsal of an uncommitted tree: the clone gets the working tree's files on top, and the record says so
        import shutil
        for name in sh(["git", "ls-files", "-m", "-o", "--exclude-standard"], cwd=ROOT.parent).stdout.split("\n") + \
                sh(["git", "diff", "--cached", "--name-only"], cwd=ROOT.parent).stdout.split("\n"):
            source = ROOT.parent / name
            if name and source.is_file():
                (session / "clone" / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, session / "clone" / name)
    sh(["uv", "sync", "--python", "3.12", "-q"], cwd=clone)
    if test_keys:
        key, second_key = session / "test-keys" / f"{operator}.pem", session / "test-keys" / f"{SECOND}.pem"
    provider = "test-openssl" if test_keys else "secure-enclave"
    writers = {operator: StateWriter(session / "A" / "writer-keys").ensure(), SECOND: StateWriter(session / "B" / "writer-keys").ensure()}
    zones = RED_ZONES.read_bytes()
    listed = []
    for name, handle in ((operator, key), (SECOND, second_key)):
        entry = {"id": name, "name": f"Operator {name} (P20 session)", "categories": seed.all_categories(zones),
                 "keys": [seed.key_entry(_public(handle, test_keys), provider, user_verification=test_keys,
                                         counter="monotonic" if test_keys else "none", enrolled=date.today().isoformat())]}
        if name == SECOND:
            entry[p18policy.STATE_WRITERS] = [" ".join(writers[SECOND].public.read_text().split()[:2])]
        listed.append(entry)
    host = session / "host"
    host.mkdir()
    confirmation = LocalBareState(host / "confirmation.git").init()
    first = confirmation.seed(seed.seed_files(build.tree(), seed.operators_file(listed), zones), "Seed of the P20 operator session's state")
    confirmation.protect(first, writers[operator].allowed_signers)
    work = LocalBareWork(host / "work.git").init()
    root = work.seed(canonical.encode({"schema": "factory.work-root/1", "confirmation_seed": first}))
    work.protect(root, confirmation.url, first, writers[operator].allowed_signers)
    policy = json.loads((ROOT / "prototypes" / "p20-scheduler" / "policy.json").read_text()) | {"reminders_s": REMINDERS_S, "work_fetch_s": 10}
    (session / "policy.json").write_text(json.dumps(policy, indent=1))
    for side, name, handle, flow, code in (("A", operator, key, "short", ROOT), ("B", SECOND, second_key, "host-only", clone)):
        home = session / side
        home.mkdir(exist_ok=True)
        (home / "factory.json").write_text(json.dumps({
            "operator": name, "machine": f"{name}-mac", "state_origin": confirmation.url, "state_seed": first,
            "state_signers": str(writers[operator].allowed_signers), "work_origin": work.url, "work_root": root,
            "writer_keys": str(home / "writer-keys"), "key": str(handle), "provider": provider, "runtime": "apple-container",
            "self_test_flow": flow, "policy": str(session / "policy.json"), "notify": not test_keys, "code": str(code)}, indent=1))
    (session / "session.json").write_text(json.dumps({"operator": operator, "second": SECOND, "test_keys": test_keys, "prepared": time.time(), "dirty": bool(state),
                                                      "commit": sh(["git", "rev-parse", "HEAD"], cwd=ROOT.parent).stdout.strip(), "events": []}, indent=1))
    say(f"Prepared: {session}\nThe seed's hash is {first}. Both operators' keys are listed in it; nothing was signed.")
    return session


# -- run --------------------------------------------------------------------------------------------------------------------

class Driver:
    def __init__(self, session: Path, script: list | None):
        self.session, self.script = session, script
        self.info = json.loads((session / "session.json").read_text())
        self.homes = {side: json.loads((session / side / "factory.json").read_text()) for side in "AB"}
        self.procs: dict[str, subprocess.Popen] = {}
        from p20.cli import Home
        self.home = Home(session / "A", "driver")  # the driver proposes requests as the first factory's Z1 does

    def note(self, event: str, **data) -> None:
        self.info["events"].append({"event": event, "at": time.time(), **data})
        (self.session / "session.json").write_text(json.dumps(self.info, indent=1))

    def _python(self, side: str, module: str, *args: str) -> list[str]:
        code = Path(self.homes[side]["code"])
        return ["uv", "run", "--project", str(code), "python", "-m", module, "--home", str(self.session / side), *args]

    def _env(self, side: str) -> dict:
        code = Path(self.homes[side]["code"])
        paths = [code, code / "shared", code / "shared" / "stub_agent", *sorted((code / "prototypes").glob("*/src"))]
        return os.environ | {"PYTHONPATH": os.pathsep.join(str(p) for p in paths), "PYTHONUNBUFFERED": "1"}

    def start_schedulers(self) -> None:
        cells = {"A": ["--cells", "sim" if self.info["test_keys"] else "real", "--cell-s", "45", "--load", "0.5"],
                 "B": ["--cells", "sim", "--cell-s", "45", "--load", "0.5"]}
        for side in "AB":
            log = (self.session / side / "scheduler.log").open("a")
            self.procs[side] = subprocess.Popen(self._python(side, "p20.cli", "run", *cells[side]), cwd=self.homes[side]["code"], env=self._env(side),
                                                stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        deadline = time.time() + 300
        while not all((self.session / side / "control" / "in").is_dir() for side in "AB"):
            if time.time() > deadline or any(p.poll() is not None for p in self.procs.values()):
                raise SystemExit("a scheduler did not start: see scheduler.log in the session's A and B folders")
            time.sleep(1)
        self.note("schedulers-started")

    def stop_schedulers(self) -> None:
        for side in "AB":
            (self.session / side / "stop").write_text("")
        for proc in self.procs.values():
            try:
                proc.wait(timeout=180)
            except subprocess.TimeoutExpired:
                proc.terminate()
        self.note("schedulers-stopped")

    def command(self, line: str, answers: list[str] | None = None) -> int:
        """Run one factory command the operator typed, in that factory's own code and home, on this terminal."""
        side = "A"
        if line[:2].upper() == "B:":
            side, line = "B", line[2:]
        words = line.split()
        if len(words) < 2 or words[0] != "factory" or words[1] not in ("confirm", "sync", "inbox", "status", "rollback", "apply-ready"):
            say("Type a factory command: factory inbox | factory confirm <code> | factory sync | factory rollback | factory status (prefix B: for the second factory)")
            return 64
        started = time.time()
        proc = subprocess.run(self._python(side, "p20.cli", *words[1:]), cwd=self.homes[side]["code"], env=self._env(side),
                              input="\n".join(answers) + "\n" if answers is not None else None, text=True if answers is not None else None)
        self.note("command", side=side, line=line.strip(), wall_s=round(time.time() - started, 1), exit=proc.returncode)
        return proc.returncode

    def step(self, title: str, tell: str, done, expected: list | None = None) -> None:
        """One step: say what was set up, then take the operator's commands until `done()` holds."""
        say(f"\n=== {title} ===\n{tell}")
        self.note("step", title=title)
        scripted = list(expected or []) if self.script is not None else None
        while True:
            self.home.machine.flow.store._memo = None
            try:
                self.home.machine.fetch()
            except Exception:  # noqa: BLE001 - the driver only looks; the factories do their own fetching
                pass
            if done():
                say(f"--- done: {title}")
                return
            if scripted is not None:
                if not scripted:
                    time.sleep(3)
                    if not hasattr(self, "_waited"):
                        self._waited = time.time()
                    if time.time() - self._waited > 240:
                        raise SystemExit(f"the rehearsal's script ran out before the step was done: {title}")
                    continue
                self._waited = time.time()
                line, answers = scripted.pop(0)
                say(f"[rehearsal] {line}   answers: {answers}")
                self.command(line, answers)
            else:
                self.command(input("factory session> ").strip())

    # -- what the session sets up ------------------------------------------------------------------------------------------

    def state(self):
        self.home.flow.store._memo = None
        return self.home.flow.state()

    def code_of(self, request: str) -> str:
        return canonical.short_code(request)

    def applied(self, request: str):
        return lambda: request in self.state().history.applied

    def wait_inbox(self, request: str, side: str = "A") -> None:
        """Until the scheduler has parked the request and told the operator: nothing is typed before the notification."""
        operator = self.homes[side]["operator"]
        deadline = time.time() + 180
        while time.time() < deadline:
            if self.home.work.read().inbox.get(f"{operator}/{request}"):
                return
            time.sleep(2)
        raise SystemExit("no inbox entry appeared for the request: is the scheduler running?")

    def release_request(self, tree: dict[str, bytes], rationale: str, weakening: bool = False) -> str:
        def stand_in(core: dict) -> dict:
            return {"replay": {"recorded-stand-in": {"release": core["change"], "gate_set": core["gate_set"], "cases": [], "not_replayed": [],
                                                     "passed": 0, "errors": 0, "wall_ms": 0, "cached": True, "capped": False}},
                    "suite": {}, "consequences": [STAND_IN_NOTE]}
        request = self.home.machine.propose_release(tree, rationale, **({"evidence": stand_in} if weakening else {}))
        self.note("request", kind="release", request=request, code=self.code_of(request))
        return request

    def list_request(self, kind: str, change, rationale: str) -> str:
        control = self.state().control
        current = json.loads(control.red_zones_bytes if kind == rq.KIND_RED_ZONES else control.operators_bytes)
        change(current)
        request = self.home.machine.propose_change(kind, (json.dumps(current, indent=2, sort_keys=kind == rq.KIND_OPERATORS) + "\n").encode(), rationale)
        self.note("request", kind=kind, request=request, code=self.code_of(request))
        return request

    def tree(self) -> dict[str, bytes]:
        view = self.state().release_view()
        return {name: view.read(name) for name in view.entries}

    def machine_on(self, side: str) -> str:
        return json.loads((self.session / side / "release-ops" / "machine.json").read_text())["current"]

    def run(self) -> None:
        a, b = self.homes["A"]["operator"], self.homes["B"]["operator"]
        say(f"Two factories: yours ({a}), and the second operator's ({b}) from a fresh clone. Type each command yourself when a notification\n"
            "tells you something waits. Touch the key only after you typed a code you can see.")
        self.start_schedulers()
        policy = "store/policy.json"

        def fewer_files(tree: dict[str, bytes], by: int) -> dict[str, bytes]:
            value = json.loads(tree[policy])
            value["size"]["max_files"] -= by
            return tree | {policy: (json.dumps(value, indent=2) + "\n").encode()}

        # 1. a release that needs one signature: confirm, apply, switch, self-test, keep
        r1 = self.release_request(fewer_files(self.tree(), 1), "one file fewer per change")
        self.wait_inbox(r1)
        code = self.code_of(r1)
        self.step("1. A request for you: a stricter size limit (one signature)",
                  f"A notification should have told you. Run: factory confirm {code}\nIt will ask for the code, one touch, then switch and self-test (about a minute). Keep the release.",
                  lambda: r1 in self.state().history.applied and self.machine_on("A") == self.state().control.release,
                  [(f"factory confirm {code}", [code, "y"])])
        # 2. the second factory pulls it: approve and keep
        self.step("2. The second factory pulls that release: approve and keep",
                  "On the second factory run: B: factory sync\nRead what the pull brings, approve the switch, and keep the release after its self-test.",
                  lambda: self.machine_on("B") == self.state().control.release, [("B: factory sync", ["y", "y"])])
        # 3 and 4. two requests that need two signatures, the second from the fresh clone
        for n, (kind, change, what) in enumerate((
                (rq.KIND_RED_ZONES, lambda z: z.update(expiry_days=z["expiry_days"] - 1), "a shorter expiry for requests"),
                (rq.KIND_OPERATORS, lambda o: o["operators"][1].update(name="The second operator (renamed in the P20 session)"), "the second operator's display name")), 3):
            request = self.list_request(kind, change, what)
            self.wait_inbox(request)
            code = self.code_of(request)
            self.step(f"{n}. A request that needs two signatures: {what}",
                      f"Run: factory confirm {code}   then, as the second operator: B: factory confirm {code}",
                      self.applied(request), [(f"factory confirm {code}", [code, "y"]), (f"B: factory confirm {code}", [code, "y"])])
        # 5. a second release; the second factory approves the pull and rolls back, then catches up
        r4 = self.release_request(fewer_files(self.tree(), 1), "one file fewer again")
        self.wait_inbox(r4)
        code = self.code_of(r4)
        self.step("5a. Another release for you (one signature)", f"Run: factory confirm {code}  and keep it.",
                  lambda: r4 in self.state().history.applied and self.machine_on("A") == self.state().control.release,
                  [(f"factory confirm {code}", [code, "y"])])
        before = self.machine_on("B")
        rolled = {"seen": False}

        def rolled_back() -> bool:
            ledger = self.session / "B" / "ledger-scheduler.jsonl"
            rolled["seen"] = rolled["seen"] or (ledger.is_file() and "machine-rolled-back" in ledger.read_text())
            return rolled["seen"] and self.machine_on("B") == before
        self.step("5b. The second factory pulls it, approves, and ROLLS BACK after the self-test",
                  "Run: B: factory sync   Approve the switch. When it shows the readings, answer n to roll back one step.",
                  rolled_back, [("B: factory sync", ["y", "n"])])
        self.step("5c. The second factory catches up", "Run: B: factory sync   Approve and keep this time.",
                  lambda: self.machine_on("B") == self.state().control.release, [("B: factory sync", ["y", "y"])])
        # 6. a request left pending while the Mac sleeps
        pending = self.list_request(rq.KIND_RED_ZONES, lambda z: z.update(expiry_days=z["expiry_days"] - 1), "a shorter expiry again")
        self.wait_inbox(pending)
        code = self.code_of(pending)
        self.note("sleep-asked", request=pending)
        if self.script is None:
            say(f"\n=== 6. A request left pending while the Mac sleeps ===\nRequest {code} waits for both operators. Do NOT sign it yet.\n"
                f"Put the Mac to sleep now (Apple menu, Sleep) for 3 to 5 minutes, wake it, and press Return here.")
            input()
        else:
            say("\n=== 6. [rehearsal] both schedulers are suspended with SIGSTOP for 150 s, in place of sleep ===")
            for proc in self.procs.values():  # the whole process group: the scheduler is a child of the launcher
                os.killpg(proc.pid, signal.SIGSTOP)
            time.sleep(SLEEP_MIN_S)
            for proc in self.procs.values():
                os.killpg(proc.pid, signal.SIGCONT)
        self.note("woke", request=pending)
        say("Awake. Give the schedulers half a minute, then look at what waits: factory inbox")
        time.sleep(30)
        self.step("6. After the sleep: the request that waited",
                  f"Run: factory inbox   then factory confirm {code}   then B: factory confirm {code}",
                  self.applied(pending), [("factory inbox", []), (f"factory confirm {code}", [code, "y"]), (f"B: factory confirm {code}", [code, "y"])])
        # 7. a release whose self-test fails: both sign, both machines refuse it
        tree = self.tree()
        text = tree[VERIFIER].decode()
        if COUNTER_CHECK not in text:
            raise SystemExit("cannot build the release with a planted fault: the verifier's counter check moved")
        bad = self.release_request(tree | {VERIFIER: text.replace(COUNTER_CHECK, "if False:  # planted for the P20 session", 1).encode()},
                                   "PLANTED FAULT for the P20 session: removes the signature-counter check", weakening=True)
        self.wait_inbox(bad)
        code = self.code_of(bad)
        weakenings = "1"
        self.step("7. A release with a planted fault (two signatures). Sign it: its self-test must refuse it",
                  f"Run: factory confirm {code}   then B: factory confirm {code}\nThe request says it weakens the factory; type the number of weakenings it lists.\n"
                  "After the second signature the release applies, the self-test fails, and the factory goes back on its own. Then run: factory sync",
                  lambda: bad in self.state().history.applied and all(
                      self.state().control.release in json.loads((self.session / s / "release-ops" / "machine.json").read_text())["refused"] for s in "AB"),
                  [(f"factory confirm {code}", [code, weakenings]), (f"B: factory confirm {code}", [code, weakenings]), ("factory sync", ["y"]),
                   ("B: factory sync", ["y"])])
        say("\nThe session is over. Stopping both schedulers ...")
        self.stop_schedulers()
        say(f"Now: python -m p20.opsession report --session {self.session}")


# -- report -----------------------------------------------------------------------------------------------------------------

def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.is_file() else []


def report(session: Path) -> dict:
    info = json.loads((session / "session.json").read_text())
    commands = {side: _lines(session / side / "commands.jsonl") for side in "AB"}
    ledgers = {side: _lines(session / side / "ledger-scheduler.jsonl") for side in "AB"}
    every = [c | {"side": side} for side in "AB" for c in commands[side]]

    def spread(values: list[float]) -> dict:
        values = sorted(v for v in values if v is not None)
        return {"n": len(values), "median": values[len(values) // 2], "min": values[0], "max": values[-1]} if values else {"n": 0}
    confirms = [c for c in every if c["command"] == "confirm" and c["result"].get("signed")]
    pulls = [c for c in every if "pull_prompt_s" in c["timings"]]
    m3 = {"what": "time spent at each prompt, not how fast a person responds to a notification",
          "confirm_request_open_s": spread([c["timings"].get("request_open_s") for c in confirms]),
          "confirm_wall_s": spread([c["wall_s"] for c in confirms]),
          "pull_approval_prompt_s": spread([c["timings"]["pull_prompt_s"] for c in pulls]),
          "keep_or_roll_back_prompt_s": spread([c["timings"].get("keep_prompt_s") for c in every if "keep_prompt_s" in c["timings"]]),
          "checkpoint_wait_s": spread([c["timings"].get("checkpoint_wait_s") for c in every if "checkpoint_wait_s" in c["timings"]]),
          "self_test_s": spread([c["timings"].get("self_test_s") for c in every if c["timings"].get("self_test_s")]),
          "commands": [{"side": c["side"], "command": c["command"], "wall_s": c["wall_s"], "timings": c["timings"], "result": c["result"]} for c in every]}
    asked, woke = (next((e["at"] for e in info["events"] if e["event"] == name), None) for name in ("sleep-asked", "woke"))
    pending = next((e["request"] for e in info["events"] if e["event"] == "sleep-asked"), "")
    m4 = {"asked_at": asked, "woke_at": woke, "away_s": round(woke - asked, 1) if asked and woke else None}
    for side in "AB":
        slept = [e["data"] for e in ledgers[side] if e["kind"] == "machine-slept" and asked and e["ts"] >= asked]
        notified = [{"at": e["ts"], "channel": e["data"].get("channel"), "n": e["data"].get("n")} for e in ledgers[side]
                    if e["kind"] == "operator-notified" and pending and e["data"].get("subject") == pending[:16]]
        m4[side] = {"scheduler_saw_a_gap": slept, "notifications_for_the_pending_request": notified,
                    "during_the_sleep": [n for n in notified if asked and woke and asked < n["at"] < woke - 5],
                    "after_waking": [n for n in notified if woke and n["at"] >= woke - 5]}
    first_signed = {}
    for c in commands["A"]:
        if c["command"] == "confirm" and c["result"].get("signed") and not c["result"].get("applied"):
            first_signed[c["started"] + c["wall_s"]] = c
    seen = [e["ts"] for e in ledgers["B"] if e["kind"] == "scheduler-transition" and e["data"].get("to") == "awaiting-second-operator"]
    delays = [round(min(t for t in seen if t >= done) - done, 1) for done in first_signed if any(t >= done for t in seen)]
    m5 = {"second_factory_signed_through_the_shared_state": sum(1 for c in commands["B"] if c["command"] == "confirm" and c["result"].get("signed")),
          "first_signature_pushed_to_second_factory_seeing_it_s": spread(delays), "fetch_interval_s": 10,
          "channel_between_the_factories": "the two repositories on the stand-in host, and nothing else"}
    steps = [t for c in every for t in c.get("machine_timings", [])]
    m6 = {"fetch_s": spread([t.get("fetch_s") for t in steps if t["step"] == "fetch"]),
          "verify_s": spread([t.get("verify_s") for t in steps if "verify_s" in t]),
          "switch_s": spread([c["timings"]["switch_s"] for c in every if c["timings"].get("switch_s")]),
          "rebuild_s": spread([t.get("rebuild_s") for t in steps if t["step"] == "rebuild"]),
          "requests_rebuilt": sum(1 for side in "AB" for e in ledgers[side] if e["kind"] == "request-rebuilt"),
          "rebuild_note": "no base moved under a waiting request in this session; the rebuild is exercised by the control a-moved-base-rebuilds-the-request",
          "pull_approval_added_to_a_confirmation_s": m3["pull_approval_prompt_s"]}
    metrics = {"rehearsal_with_software_keys": info["test_keys"], "operator_minutes": round((info["events"][-1]["at"] - info["events"][0]["at"]) / 60, 1),
               "M3": m3, "M4": m4, "M5": m5, "M6": m6, "summaries": {side: json.loads((session / side / "scheduler-summary.json").read_text())
                                                                     if (session / side / "scheduler-summary.json").is_file() else {} for side in "AB"}}
    channel = "none (rehearsal)" if info["test_keys"] else "macOS notification (osascript) and the work-state inbox"
    name = "operator-session-rehearsal" if info["test_keys"] else "operator-session"
    path = records.write("M3-M6", name, metrics, records.conditions(channel=channel, clock="real"))
    say(f"wrote {path}")
    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="p20.opsession")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--operator", default="operator")
    p.add_argument("--key", type=Path, default=Path("unused"))
    p.add_argument("--second-key", type=Path, default=Path("unused"))
    p.add_argument("--test-keys", action="store_true")
    for name in ("run", "report"):
        s = sub.add_parser(name)
        s.add_argument("--session", type=Path, required=True)
        if name == "run":
            s.add_argument("--script", action="store_true", help="a rehearsal: commands and answers come from the driver, not from a person")
    args = parser.parse_args(argv)
    if args.command != "prepare":
        args.session = args.session.resolve()  # the second factory's processes run in its clone, not here
    if args.command == "prepare":
        prepare(args.operator, args.key, args.second_key, args.test_keys)
    elif args.command == "run":
        info = json.loads((args.session / "session.json").read_text())
        if args.script and not info["test_keys"]:
            raise SystemExit("a scripted run is a rehearsal with software keys only: no script answers a real operator's prompt")
        driver = Driver(args.session, [] if args.script else None)
        try:
            driver.run()
        finally:
            for proc in driver.procs.values():
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGCONT)
                    os.killpg(proc.pid, signal.SIGTERM)
    else:
        print(json.dumps({k: v for k, v in report(args.session).items() if k in ("M4", "M5", "M6", "operator_minutes")}, indent=1)[:3000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
