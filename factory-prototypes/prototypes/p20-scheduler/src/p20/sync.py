"""Sync before the prompt, pull approval, the switch and the local rollback (0114).

A machine has two pointers. The shared one is the active release in the confirmation state, the same for everyone.
The machine's own (`machine.json`) is the confirmed release this machine has switched to. `Machine.fetch` brings the
shared state in: into a side ref, checked against the highest tip this machine has seen, verified by the verifier of
the release the machine runs (from its installed copy, in a subprocess), and only then onto the ref this machine's
readers use. It never moves the machine's pointer: `switch` does, at a checkpoint, after the operator approved.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from factory import events as ev
from p14.gitutil import git
from p14.store import ROOT, GateStore
from p18 import apply as ap, build, canonical, release as rel, request as rq, state as st, verifier

STATE_REF, FETCHED_REF = st.REF, "refs/fetched/state"
MACHINE_FILE, SEEN_FILE = "machine.json", "seen.json"
TIP_WENT_BACK, HISTORY_REWRITTEN, NOT_THIS_MACHINES_CHAIN, VERIFIER_FAILED = ("tip-went-back", "history-rewritten",
                                                                              "base-not-this-machines", "installed-verifier-failed")
NO_TARGET, TARGET_REVOKED, TARGET_NEVER_ACTIVE, NOTHING_APPROVED = ("no-rollback-target", "rollback-target-revoked",
                                                                   "rollback-target-never-confirmed", "no-approved-pull")
CHECKOUT_BEHIND = "checkout-behind-the-confirmed-release"
VERIFY_TIMEOUT_S = 300
P18_SRC = "prototypes/p18-confirmation-flow/src"
# Run with `python -I`: the only factory code on its path is the installed copy of the release in force (0114 point 4).
VERIFY = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[5])
from p18 import state as st
from p18.gitread import Repo
try:
    found = st.walk(Repo(Path(sys.argv[1])), sys.argv[2], Path(sys.argv[3]), sys.argv[4])
    print(json.dumps({"ok": True, "release": found.control.release, "module": st.__file__}))
except st.StateInvalid as exc:
    print(json.dumps({"ok": False, "code": exc.code, "why": str(exc)}))
"""


class PullRefused(RuntimeError):
    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


class RollbackRefused(RuntimeError):
    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


@dataclass
class Machine:
    """One operator machine's release operations: what the scheduler's `ops` is."""

    root: Path
    operator: str
    flow: ap.Flow  # over this machine's own copy of the confirmation state
    origin: str  # the git host's copy
    gate_store: Path
    self_test_fn: Callable[[Path, str], dict]  # (installed copy, reason) -> {passed, wall_s, readings, capped}
    evidence_fn: Callable[[dict[str, bytes]], Callable[[dict], dict]] | None = None  # for a request rebuilt on a moved base
    code_root: Path = ROOT
    timings: list[dict] = field(default_factory=list)  # M6: fetch, verify, switch and rebuild times

    def __post_init__(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        if not (self.root / MACHINE_FILE).is_file():
            self._save({"current": self.flow.state().control.release, "previous": "", "how": "first-install", "approved": "", "refused": [],
                        "proposed": []})

    # -- local files ---------------------------------------------------------------------------------------------------

    def info(self) -> dict:
        return json.loads((self.root / MACHINE_FILE).read_text())

    def _save(self, info: dict) -> None:
        (self.root / MACHINE_FILE).write_text(json.dumps(info, indent=1))

    def release(self) -> str:
        return self.info()["current"]

    def log(self, kind: str, **data) -> None:
        if self.flow.ledger is not None:
            self.flow.ledger.append(run=f"machine-{self.operator}", source=ev.SOURCE_SCHEDULER, kind=kind, **data)

    def _mirror(self) -> Path:
        return Path(self.flow.repository.url)

    def _git(self, args: list[str], check: bool = True):
        return git(args, env={"GIT_DIR": str(self._mirror())}, check=check)

    def _rev(self, name: str) -> str:
        proc = self._git(["rev-parse", "--verify", "--quiet", name], check=False)
        return proc.stdout.decode().strip() if proc.returncode == 0 else ""

    def installed(self, release_id: str = "") -> Path:
        """The installed copy of a release: a factory folder made from the release's bytes in the verified state."""
        release_id = release_id or self.release()
        folder = self.root / "installed" / release_id
        if not folder.is_dir():
            view = self.flow.state().release_view(release_id)
            tree = {name: view.read(name) for name in view.entries}
            if not tree:
                raise PullRefused(NOT_THIS_MACHINES_CHAIN, f"the verified state holds no release {release_id[:16]}")
            partial = folder.with_name(folder.name + ".partial")
            build.checkout_of(tree, partial, self.code_root)
            (partial / ".factory").mkdir(exist_ok=True)  # as a corpus replay's copy (0100 point 4): local caches named by content are shared
            shared = self.code_root / ".factory" / "environments"
            if shared.is_dir():
                (partial / ".factory" / "environments").symlink_to(shared, target_is_directory=True)
            partial.rename(folder)
        return folder

    def _install_store(self, release_id: str) -> None:
        view = self.flow.state().release_view(release_id)
        files = {name[len(rel.STORE):]: view.read(name) for name in view.entries if name.startswith(rel.STORE)}
        GateStore.install_files(files, self.gate_store, self.code_root)

    # -- fetch, never use (0114 points 2 to 4) -------------------------------------------------------------------------

    def fetch(self) -> dict:
        """Bring the host's confirmation state in. Returns {changed, tip, pending}; PullRefused if it may not be used."""
        timing = {"step": "fetch", "at": time.time()}
        started = time.monotonic()
        self._git(["fetch", "-q", self.origin, f"+{STATE_REF}:{FETCHED_REF}"])
        timing["fetch_s"] = round(time.monotonic() - started, 3)
        fetched, mine = self._rev(FETCHED_REF), self._rev(STATE_REF)
        seen_file = self.root / SEEN_FILE
        seen = json.loads(seen_file.read_text()).get(STATE_REF, mine) if seen_file.is_file() else mine
        for known in sorted({seen, mine} - {fetched, ""}):  # 0114 point 3: never leave the highest tip seen
            if self._git(["merge-base", "--is-ancestor", known, fetched], check=False).returncode != 0:
                went_back = self._git(["merge-base", "--is-ancestor", fetched, known], check=False).returncode == 0
                self._refuse(TIP_WENT_BACK if went_back else HISTORY_REWRITTEN, f"the host serves {fetched[:10]}; this machine has seen {known[:10]}")
        changed = fetched != mine
        if changed:
            started = time.monotonic()
            self._verify(fetched)
            timing["verify_s"] = round(time.monotonic() - started, 3)
            self._git(["update-ref", STATE_REF, fetched])
            self.flow.store._memo = None
            self.log(ev.KIND_PULL_FETCHED, tip=fetched, was=mine)
        seen_file.write_text(json.dumps({STATE_REF: fetched}))
        self.timings.append(timing)
        pending = self.pending()
        rebuilt = self.rebuild_stale() if changed else []
        return {"changed": changed, "tip": fetched, "pending": pending, "rebuilt": rebuilt}

    def _refuse(self, code: str, message: str) -> None:
        self.log(ev.KIND_PULL_REFUSED, code=code, detail=message[:200])
        raise PullRefused(code, message)

    def _verify(self, tip: str) -> None:
        """The fetched history, walked by the verifier of the release this machine runs, from its installed copy."""
        copy = self.installed()
        pin = self.flow.store.pin
        proc = subprocess.run([sys.executable, "-I", "-c", VERIFY, str(self._mirror()), pin.seed, pin.signers, tip, str(copy / P18_SRC)],
                              capture_output=True, text=True, timeout=VERIFY_TIMEOUT_S, cwd=copy)
        try:
            answer = json.loads(proc.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            self._refuse(VERIFIER_FAILED, (proc.stderr or proc.stdout)[-300:])
        if not answer["ok"]:
            self._refuse(answer["code"], answer["why"])
        if not str(answer["module"]).startswith(str(copy)):
            self._refuse(VERIFIER_FAILED, "the verifier that ran is not the installed copy's")

    # -- what a pull brings, and the operator's decision (0114 points 5 and 6) -----------------------------------------

    def pending(self) -> list[dict]:
        """The releases that became active after the one this machine runs, oldest first, each with who confirmed it
        and the request that says what it changes. PullRefused if this machine's release is not on that chain."""
        state = self.flow.state()
        current = self.release()
        chain = state.history.activations
        places = [i for i, a in enumerate(chain) if a["release"] == current]
        if not places:
            self._refuse(NOT_THIS_MACHINES_CHAIN, f"release {current[:16]} was never active in the fetched history")
        if state.control.release == current:
            return []
        found = []
        for activation in chain[places[-1] + 1:]:
            by = activation["by"]
            entry = {"release": activation["release"], "gate_set": activation["gate_set"], "by": by, "confirmed_by": [], "code": "", "text": "",
                     "refused_here": activation["release"] in self.info()["refused"]}
            if by in state.history.applied:
                request = verifier.load_request(state.repo, state.tip, by)
                entry |= {"confirmed_by": state.history.applied[by]["operators"], "code": canonical.short_code(by), "text": rq.render(request)}
            found.append(entry)
        return found

    def approve(self) -> list[str]:
        """The operator approved the switch: a local decision in the ledger, not a signature."""
        pending = self.pending()
        info = self.info()
        info["approved"] = self.flow.state().control.release if pending else ""
        self._save(info)
        self.log(ev.KIND_PULL_APPROVED, operator=self.operator, releases=[p["release"] for p in pending], left=info["current"])
        return [p["release"] for p in pending]

    def decline(self) -> None:
        pending = self.pending()
        info = self.info()
        info["approved"] = ""
        self._save(info)
        self.log(ev.KIND_PULL_DECLINED, operator=self.operator, releases=[p["release"] for p in pending], stays_on=info["current"])

    def behind(self) -> bool:
        return self.flow.state().control.release != self.release()

    # -- at a checkpoint, called by the scheduler (0114 points 7 to 9) -------------------------------------------------

    def switch(self) -> dict:
        info = self.info()
        target = info["approved"]
        if not target or target != self.flow.state().control.release:
            raise PullRefused(NOTHING_APPROVED, "the operator approved no pull, or the approved release is no longer the active one")
        started = time.monotonic()
        self.installed(target)
        self._install_store(target)
        left = info["current"]
        self._save(info | {"current": target, "previous": left, "how": "pull", "approved": ""})
        took = round(time.monotonic() - started, 3)
        self.timings.append({"step": "switch", "at": time.time(), "switch_s": took, "to": target})
        return {"left": left, "to": target, "switch_s": took}

    def rollback_target(self) -> str:
        """The one release a local rollback may restore, or RollbackRefused: the previous one, if it was confirmed and
        is not revoked. After a rollback there is none."""
        info = self.info()
        target = info["previous"]
        if not target:
            raise RollbackRefused(NO_TARGET, "one step back only: there is no release before this one on this machine")
        state = self.flow.state()
        if target in state.control.revocations:
            raise RollbackRefused(TARGET_REVOKED, target[:16])
        if not any(a["release"] == target for a in state.history.activations):
            raise RollbackRefused(TARGET_NEVER_ACTIVE, target[:16])
        return target

    def go_back(self, reason: str) -> dict:
        info = self.info()
        try:
            target = self.rollback_target()
        except RollbackRefused as exc:
            self.log(ev.KIND_MACHINE_ROLLBACK_REFUSED, code=exc.code, reason=reason)
            raise
        self.installed(target)
        self._install_store(target)
        left = info["current"]
        refused = info["refused"] + ([left] if reason == "self-test-failed" else [])
        self._save(info | {"current": target, "previous": "", "how": f"rollback:{reason}", "refused": refused})
        self.log(ev.KIND_MACHINE_ROLLED_BACK, left=left, to=target, reason=reason, operator=self.operator)
        return {"left": left, "to": target, "reason": reason}

    def keep(self) -> None:
        self.log(ev.KIND_RELEASE_KEPT, release=self.release(), operator=self.operator)

    def self_test(self, reason: str) -> dict:
        result = self.self_test_fn(self.installed(), reason)
        readings = self.root / "readings.jsonl"
        with readings.open("a") as out:
            out.write(json.dumps({"release": self.release(), "reason": reason, "at": time.time(), "passed": result["passed"],
                                  "wall_s": result["wall_s"], "readings": result.get("readings", {})}) + "\n")
        self.log(ev.KIND_HEALTH_READINGS, release=self.release(), reason=reason, readings=result.get("readings", {}))
        return result

    def readings(self, release_id: str) -> list[dict]:
        path = self.root / "readings.jsonl"
        lines = [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []
        return [line for line in lines if line["release"] == release_id]

    def apply(self, request: str) -> dict:
        after = ap.apply(self.flow, request)
        return {"release": after.control.release, "tip": after.tip}

    # -- requests ------------------------------------------------------------------------------------------------------

    def open_requests(self) -> list[dict]:
        """Every open request with who can still give a signature it needs."""
        state = self.flow.state()
        found = []
        for request_hash in state.open_requests(int(time.time())):
            request = verifier.load_request(state.repo, state.tip, request_hash)
            core, info = request["core"], state.history.requests[request_hash]
            signed = sorted({c["operator"] for c in state.history.confirmations if c["request"] == request_hash})
            eligible = [o.id for o in state.control.operators.eligible(core["categories"])]
            needed = [o for o in eligible if o not in signed] if len(signed) < core["required_signatures"] else []
            found.append({"request": request_hash, "code": canonical.short_code(request_hash), "kind": core["kind"], "needed": needed,
                          "signed_by": signed, "required": core["required_signatures"], "expires": info["expires"], "base": core["base"]})
        return found

    def request_outcome(self, request_hash: str) -> str:
        history = self.flow.state().history
        if request_hash in history.applied:
            return "applied"
        if request_hash in history.rejected:
            return "rejected"
        info = history.requests.get(request_hash)
        return "expired" if info and time.time() >= info["expires"] else "lapsed"

    def propose_release(self, tree: dict[str, bytes], rationale: str = "", **kw) -> str:
        request = ap.propose_release(self.flow, tree, rationale, **kw)
        info = self.info()
        self._save(info | {"proposed": [*info["proposed"], request]})
        return request

    def propose_change(self, kind: str, candidate: bytes, rationale: str = "") -> str:
        return ap.propose_change(self.flow, kind, candidate, rationale)

    def rebuild_stale(self) -> list[tuple[str, str]]:
        """0114 point 10: a request this machine proposed whose base has moved is rebuilt against the new base, with a new
        replay where one is needed. The old one lapses. Returns [(old, new)]."""
        state = self.flow.state()
        info = self.info()
        rebuilt = []
        for old in info["proposed"]:
            known = state.history.requests.get(old)
            if not known or old in state.history.applied or old in state.history.rejected or known["base"] == state.control.base:
                continue
            request = verifier.load_request(state.repo, state.tip, old)
            core = request["core"]
            if core["kind"] not in (rq.KIND_RELEASE, rq.KIND_STORE) or core["change"] == state.control.release:
                continue
            started = time.monotonic()
            view = state.release_view(core["change"])
            tree = {name: view.read(name) for name in view.entries}
            evidence = self.evidence_fn(tree) if self.evidence_fn else None
            try:
                new = ap.propose_release(self.flow, tree, request["envelope"]["rationale"]["text"], evidence=evidence)
            except (verifier.Refused, rq.RequestError) as exc:
                self.log(ev.KIND_REQUEST_REBUILT, old=old, new="", refused=getattr(exc, "code", str(exc))[:80])
                continue
            rebuilt.append((old, new))
            self.timings.append({"step": "rebuild", "at": time.time(), "rebuild_s": round(time.monotonic() - started, 3)})
            self.log(ev.KIND_REQUEST_REBUILT, old=old, new=new, base=state.control.base)
        if rebuilt:
            olds = {o for o, _n in rebuilt}
            self._save(self.info() | {"proposed": [p for p in info["proposed"] if p not in olds] + [n for _o, n in rebuilt]})
        return rebuilt
