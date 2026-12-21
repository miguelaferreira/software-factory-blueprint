"""How the operator's command reaches the scheduler (0109 point 1: only the scheduler dispatches, switches, applies).

`Direct` holds the scheduler in the same process and ticks it while it waits: tests, simulations, the corpus.
`FileClient` and `FileServer` pass the same calls between two processes through a folder under the machine's own
state, which no cell mounts. A call names an operation from a fixed list; nothing in it carries text into a decision.
"""

from __future__ import annotations

import json
import secrets
import time
from pathlib import Path

from p20 import checkpoint as cp, states as st
from p20.scheduler import HELD, Scheduler

OPERATIONS = ("seek", "switch", "roll_back", "apply", "release", "status")
POLL_S = 0.2


def _status(scheduler: Scheduler) -> dict:
    return {"machine": scheduler.book.machine, "busy": sorted(scheduler.workers.cells().values()) + scheduler.workers.gates(),
            "ready": len(scheduler.ready()), "requests": dict(scheduler.book.requests), "at_checkpoint": scheduler.at_checkpoint()}


def _call(scheduler: Scheduler, operation: str, argument: str) -> dict:
    """One operation that needs no waiting. Raises what the scheduler raises."""
    if operation == "switch":
        return scheduler.switch()
    if operation == "roll_back":
        return scheduler.roll_back()
    if operation == "apply":
        return scheduler.apply(argument)
    if operation == "release":
        scheduler.release()
    return _status(scheduler)


class Direct:
    def __init__(self, scheduler: Scheduler):
        self.scheduler = scheduler

    def seek(self, strategy: str = cp.DRAIN) -> dict:
        s = self.scheduler
        found = s.seek(strategy)
        while not found.outcome:
            s.tick()
            if found.outcome:
                break
            s.clock.wait_until(min(s.next_time(), found.since + s.policy.pause_limit_s))
        return {"outcome": found.outcome, "wait_s": round(found.wait_s, 1), "strategy": found.strategy.name,
                "discarded_usd": found.discarded_usd, "still_running": _status(s)["busy"]}

    def switch(self) -> dict:
        return _call(self.scheduler, "switch", "")

    def roll_back(self) -> dict:
        return _call(self.scheduler, "roll_back", "")

    def apply(self, request: str) -> dict:
        return _call(self.scheduler, "apply", request)

    def release(self) -> dict:
        return _call(self.scheduler, "release", "")

    def status(self) -> dict:
        return _status(self.scheduler)


class FileServer:
    """The scheduler's side: `poll` is called on every tick."""

    def __init__(self, scheduler: Scheduler, folder: Path):
        self.scheduler, self.inbox, self.outbox = scheduler, folder / "in", folder / "out"
        self.inbox.mkdir(parents=True, exist_ok=True)
        self.outbox.mkdir(parents=True, exist_ok=True)
        self._seeks: dict[str, object] = {}

    def _answer(self, ident: str, body: dict) -> None:
        tmp = self.outbox / f"{ident}.tmp"
        tmp.write_text(json.dumps(body))
        tmp.replace(self.outbox / f"{ident}.json")

    def poll(self) -> None:
        for path in sorted(self.inbox.glob("*.json")):
            ident = path.stem
            try:
                call = json.loads(path.read_text())
                operation, argument = call["operation"], str(call.get("argument", ""))
                if operation not in OPERATIONS:
                    raise ValueError("unknown operation")
            except (ValueError, KeyError, TypeError):
                path.unlink(missing_ok=True)
                continue
            path.unlink()
            try:
                if operation == "seek":
                    if argument not in cp.STRATEGIES:
                        raise ValueError("unknown strategy")
                    self._seeks[ident] = self.scheduler.seek(argument)
                else:
                    self._answer(ident, {"ok": True, "result": _call(self.scheduler, operation, argument)})
            except Exception as exc:  # noqa: BLE001 - the operator's command gets the reason, the scheduler goes on
                self._answer(ident, {"ok": False, "code": getattr(exc, "code", type(exc).__name__), "why": str(exc)[:300]})
        for ident, found in list(self._seeks.items()):
            if found.outcome:
                del self._seeks[ident]
                if found.outcome == HELD and self.scheduler.book.machine == st.HELD:
                    self.scheduler.extend_hold()
                self._answer(ident, {"ok": True, "result": {"outcome": found.outcome, "wait_s": round(found.wait_s, 1),
                                                           "strategy": found.strategy.name, "discarded_usd": found.discarded_usd,
                                                           "still_running": _status(self.scheduler)["busy"]}})


class ControlError(RuntimeError):
    def __init__(self, code: str, why: str = ""):
        super().__init__(f"{code}: {why}" if why else code)
        self.code = code


class FileClient:
    """The operator command's side. `timeout_s` bounds how long it waits for a scheduler that may not be running."""

    def __init__(self, folder: Path, timeout_s: float = 3600.0, say=print):
        self.inbox, self.outbox, self.timeout_s, self.say = folder / "in", folder / "out", timeout_s, say

    def _send(self, operation: str, argument: str = "") -> dict:
        if not self.inbox.is_dir():
            raise ControlError("scheduler-not-running", "no scheduler has served this machine's folder")
        ident = f"{int(time.time() * 1000)}-{secrets.token_hex(4)}"
        tmp = self.inbox / f"{ident}.tmp"
        tmp.write_text(json.dumps({"operation": operation, "argument": argument}))
        tmp.replace(self.inbox / f"{ident}.json")
        answer, deadline = self.outbox / f"{ident}.json", time.monotonic() + self.timeout_s
        while not answer.is_file():
            if time.monotonic() > deadline:
                raise ControlError("scheduler-not-answering", operation)
            time.sleep(POLL_S)
        body = json.loads(answer.read_text())
        answer.unlink()
        if not body["ok"]:
            raise ControlError(body["code"], body["why"])
        return body["result"]

    def seek(self, strategy: str = cp.DRAIN) -> dict:
        return self._send("seek", strategy)

    def switch(self) -> dict:
        return self._send("switch")

    def roll_back(self) -> dict:
        return self._send("roll_back")

    def apply(self, request: str) -> dict:
        return self._send("apply", request)

    def release(self) -> dict:
        return self._send("release")

    def status(self) -> dict:
        return self._send("status")
