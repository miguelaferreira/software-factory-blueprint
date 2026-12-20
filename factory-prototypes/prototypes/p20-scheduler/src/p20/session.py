"""The factory command an operator starts in a terminal (0113 point 5, 0114): sync, the pull prompt, the request, the
typed code, one touch.

The order is fixed. Nothing is shown before the sync. The key is asked once, by this command, only after the operator
typed the short code of the request on the screen. The scheduler is asked for a checkpoint when a switch or an apply
needs one, and does those steps itself; this command never dispatches, switches or applies.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from factory import events as ev
from p18 import canonical
from p18.confirm import confirm as p18_confirm
from p20 import checkpoint as cp, readings as rd
from p20.scheduler import HELD
from p20.sync import Machine, PullRefused, RollbackRefused

ASK_SWITCH = "Switch this machine to it? [y/N] "
ASK_KEEP = "Keep this release? [Y/n: roll back one step] "
ASK_STOP = "No checkpoint within the pause limit. Stop the running cells and requeue their tasks? [y/N] "
ASK_CODE = "Type this request's code ({code}) to go on, anything else to stop: "
TOUCH_RULE = "Touch the key only after you typed a code you can see. A prompt at any other moment is a security event: press Cancel and report it."
NO_SUCH_REQUEST = "no-open-request-with-that-code"


@dataclass
class OperatorSession:
    machine: Machine
    control: object  # control.Direct or control.FileClient
    key: object | None  # adapters.presence.interface.PresenceKey; None for commands that sign nothing
    lock_dir: Path
    ask: Callable[[str], str] = input
    say: Callable[[str], None] = print
    strategy: str = cp.DRAIN
    timings: dict = field(default_factory=dict)
    clock: Callable[[], float] = time.monotonic

    def _log(self, kind: str, **data) -> None:
        if self.machine.flow.ledger is not None:
            self.machine.flow.ledger.append(run=f"command-{self.machine.operator}", source=ev.SOURCE_OPERATOR_COMMAND, kind=kind, **data)

    def _timed_ask(self, name: str, prompt: str) -> str:
        started = self.clock()
        answer = self.ask(prompt)
        self.timings[name] = round(self.timings.get(name, 0.0) + self.clock() - started, 2)
        return answer.strip()

    def _checkpoint(self) -> bool:
        """A held checkpoint, or False with the operator told why. Work in flight is stopped only if they say so."""
        found = self.control.seek(self.strategy)
        self.timings["checkpoint_wait_s"] = round(self.timings.get("checkpoint_wait_s", 0.0) + found["wait_s"], 1)
        if found["outcome"] == HELD:
            return True
        self.say(f"The factory did not reach a safe checkpoint within the pause limit. Still running: {', '.join(found['still_running']) or 'a gate run'}.")
        if self._timed_ask("stop_prompt_s", ASK_STOP).lower() in ("y", "yes"):
            return self.control.seek(cp.STOP_AND_REQUEUE)["outcome"] == HELD
        self.say("Nothing was stopped. The request waits; run the command again later.")
        return False

    # -- sync and the pull prompt ----------------------------------------------------------------------------------------

    def sync(self) -> dict:
        """`factory sync`: fetch, verify, and if the pull brings releases, ask for the switch. The checkpoint is given
        back when it is over. Returns what happened; `current` says whether this machine runs the active release."""
        try:
            return self._sync()
        finally:
            self.control.release()

    def _sync(self) -> dict:
        started = self.clock()
        try:
            fetched = self.machine.fetch()
        except PullRefused as exc:
            self.say(f"The pull was refused ({exc.code}): {exc}\nThis machine stays on release {self.machine.release()[:16]}.")
            return {"refused": exc.code, "current": False}
        self.timings["sync_s"] = round(self.clock() - started, 2)
        for old, new in fetched["rebuilt"]:
            self.say(f"The base moved: request {canonical.short_code(old)} was rebuilt as {canonical.short_code(new)}. The old one lapses.")
        pending = fetched["pending"]
        if not pending:
            return {"current": True, "switched": False}
        if pending[-1]["refused_here"]:
            # The active release failed its self-test on this machine. Asking to switch to it again would go round in
            # a circle, and the request that replaces it is built on it: it is shown from the release this machine runs.
            self.say(f"The active release {pending[-1]['release'][:16]} was REFUSED on this machine by a failed self-test. This machine stays on "
                     f"{self.machine.release()[:16]}; requests are shown from here so that a release that replaces it can be confirmed.")
            return {"current": False, "refused_here": True}
        self.say(f"The pull brings {len(pending)} confirmed release(s) after the one this machine runs ({self.machine.release()[:16]}):")
        for entry in pending:
            self.say(f"\n== release {entry['release'][:16]}, confirmed by {', '.join(entry['confirmed_by']) or entry['by']}"
                     + (" (REFUSED on this machine before, by a failed self-test)" if entry["refused_here"] else "") + " ==")
            self.say(entry["text"] or "(became active by a rollback record)")
        if self._timed_ask("pull_prompt_s", ASK_SWITCH).lower() not in ("y", "yes"):
            self.machine.decline()
            self.say("Declined. This machine stays on its release; requests built on the newer one wait for you.")
            return {"current": False, "declined": True}
        self.machine.approve()
        return self._switch()

    def _switch(self) -> dict:
        if not self._checkpoint():
            return {"current": False, "waiting": True}
        before = self.machine.readings(self.machine.release())
        result = self.control.switch()
        self.timings["switch_s"] = result.get("switch_s", 0.0)
        self.timings["self_test_s"] = round(result.get("wall_s", 0.0), 1)
        if result["refused"]:
            self.say(f"The self-test FAILED on release {result['to'][:16]}. The factory refused it and went back to {result['left'][:16]}.")
            self.control.release()
            return {"current": False, "refused_release": result["to"]}
        self.say(f"Switched to {result['to'][:16]}. Self-test passed in {result['wall_s']:.0f} s. Health readings, before and after:")
        for line in rd.compare(before, result.get("readings", {})):
            self.say("  " + line)
        if self._timed_ask("keep_prompt_s", ASK_KEEP).lower() in ("n", "no"):
            try:
                went = self.control.roll_back()
                self.say(f"Rolled back one step, to {went['to'][:16]}. To withdraw the release for everyone, propose a revocation.")
            except Exception as exc:  # noqa: BLE001
                self.say(f"The rollback was refused: {exc}")
            self.control.release()
            return {"current": False, "rolled_back": True}
        self.machine.keep()
        return {"current": True, "switched": True}

    def roll_back(self) -> dict:
        """The operator's own decision, any time later: one step back, at a checkpoint."""
        try:
            self.machine.rollback_target()
        except RollbackRefused as exc:
            self.say(f"No rollback: {exc}")
            return {"rolled_back": False, "code": exc.code}
        if not self._checkpoint():
            return {"rolled_back": False, "waiting": True}
        went = self.control.roll_back()
        self.control.release()
        self.say(f"Rolled back one step, to {went['to'][:16]}.")
        return {"rolled_back": True} | went

    # -- the request -----------------------------------------------------------------------------------------------------

    def confirm(self, code: str) -> dict:
        total = self.clock()
        synced = self._sync()
        if not synced.get("current") and not synced.get("refused_here"):
            if self.machine.behind():
                self.say("This machine does not run the active confirmed release, so no request built on it is shown.")
            self.control.release()
            return {"signed": False, "sync": synced, "timings": self.timings}
        state = self.machine.flow.state()
        known = [h for h in state.open_requests(int(time.time())) if canonical.short_code(h) == code.strip().upper()]
        if len(known) != 1:
            self.say(f"There is no open request with the code {code!r}. Nothing to sign; if a notification sent you here, report it.")
            self.control.release()
            return {"signed": False, "code": NO_SUCH_REQUEST, "sync": synced, "timings": self.timings}
        request = known[0]
        shown = canonical.short_code(request)

        def ask(prompt: str) -> str:
            typed = self._timed_ask("request_prompt_s", ASK_CODE.format(code=shown)).upper()
            if typed != shown:
                return "n"
            return "y" if prompt.startswith("Sign request") else self._timed_ask("request_prompt_s", prompt)
        self.say(TOUCH_RULE)
        result = p18_confirm(self.machine.flow, self.key, self.machine.operator, request, self.lock_dir, ask=ask, say=self.say)
        self.timings["request_open_s"] = result.get("opened_s", 0.0)
        applied = False
        if result.get("ready"):
            if self._checkpoint():
                self.control.apply(request)
                applied = True
                self.say("Applied.")
                self.machine.fetch()
                pending = self.machine.pending()
                if pending and not pending[-1]["refused_here"]:  # the release this operator just confirmed: the same switch, self-test and choice
                    self.machine.approve()
                    self._switch()
            else:
                self.say("Signed. The apply waits for a checkpoint: run `factory sync` later.")
        elif result.get("signed"):
            self.say("Signed. The request waits for the other operator's signature.")
        self.control.release()
        self.timings["total_s"] = round(self.clock() - total, 1)
        self._log(ev.KIND_OPERATOR_NOTIFIED, channel="command", notice="confirm-finished", code=shown, signed=bool(result.get("signed")), applied=applied)
        return {"signed": bool(result.get("signed")), "applied": applied, "request": request, "sync": synced, "timings": self.timings}

    def apply_ready(self) -> list[str]:
        """Apply every request that has its signatures (the first operator's machine, after the second signed)."""
        self.machine.fetch()
        applied = []
        for r in self.machine.open_requests():
            if len(r["signed_by"]) >= r["required"] and self._checkpoint():
                self.control.apply(r["request"])
                applied.append(r["request"])
        if applied:
            self.machine.fetch()
            pending = self.machine.pending()
            if pending and not pending[-1]["refused_here"]:
                self.machine.approve()
                self._switch()
        self.control.release()
        return applied

    def inbox(self, work_state) -> list[dict]:
        """What waits for this operator, from the work state: newest entry per subject."""
        found = []
        for key, entries in sorted(work_state.inbox.items()):
            operator, subject = key.split("/", 1)
            if operator == self.machine.operator and subject not in work_state.settled:
                last = entries[-1]
                found.append({"subject": subject[:16], "kind": last["kind"], "code": last["code"], "command": last["command"], "entries": len(entries)})
        for item in found:
            self.say(f"{item['kind']:<20} {item['code']}  run: {item['command']}" + (f"  ({item['entries'] - 1} reminder(s))" if item["entries"] > 1 else ""))
        self.say(TOUCH_RULE)
        return found
