"""The scheduler's states, transitions and rules, as data (0109 points 2 to 4).

Three subjects: a task, a request, and the machine. `TRANSITIONS` lists every move that exists; `RULES` lists what a
snapshot of all three may never show. `Book.move` refuses a move that is not listed, makes one that is, checks every
rule against the result and undoes the move if one is broken. The corpus walks both tables.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from factory import events as ev

TASK, REQUEST, MACHINE = "task", "request", "machine"

# task
READY, CLAIMED, RUNNING, GATING, DONE, PARKED, REPLACED, DROPPED = ("ready", "claimed", "running", "gating", "done", "parked",
                                                                   "replaced", "dropped")
# request
AWAITING, AWAITING_SECOND, APPLIED, REJECTED, EXPIRED, LAPSED = ("awaiting-confirmation", "awaiting-second-operator", "applied",
                                                                 "rejected", "expired", "lapsed")
REFUSED = "refused"  # a request the rules refuse, and a machine that refused a release
# machine
WORKING, DRAINING, HELD, SWITCHING, SELF_TEST, ROLLED_BACK, PAUSED = ("working", "draining", "held", "switching", "self-test",
                                                                     "rolled-back", "paused")
NEW = ""  # a subject that does not exist yet

TRANSITIONS: dict[str, tuple[tuple[str, str, str], ...]] = {
    TASK: (
        (NEW, READY, "work-item-read"),
        (READY, CLAIMED, "claim-accepted"),
        (CLAIMED, RUNNING, "cell-started"),
        (CLAIMED, READY, "cell-not-started"),
        (RUNNING, GATING, "cell-finished"),
        (RUNNING, READY, "requeued"),
        (RUNNING, PARKED, "parked"),
        (RUNNING, DROPPED, "claim-lost"),
        (GATING, DONE, "merged"),
        (GATING, READY, "rejected"),
        (GATING, PARKED, "parked"),
        (GATING, DROPPED, "claim-lost"),
        (PARKED, REPLACED, "re-planned"),
    ),
    REQUEST: (
        (NEW, AWAITING, "request-parked"),
        (NEW, REFUSED, "two-signatures-not-satisfiable"),
        (AWAITING, AWAITING_SECOND, "first-signature"),
        (AWAITING, APPLIED, "every-signature"),
        (AWAITING_SECOND, APPLIED, "every-signature"),
        (AWAITING, REJECTED, "rejected"),
        (AWAITING_SECOND, REJECTED, "rejected"),
        (AWAITING, EXPIRED, "expired"),
        (AWAITING_SECOND, EXPIRED, "expired"),
        (AWAITING, LAPSED, "base-moved"),
        (AWAITING_SECOND, LAPSED, "base-moved"),
    ),
    MACHINE: (
        (NEW, WORKING, "started"),
        (WORKING, DRAINING, "checkpoint-sought"),
        (WORKING, HELD, "checkpoint-reached"),  # natural gap, stop and requeue, or an idle machine
        (DRAINING, HELD, "checkpoint-reached"),
        (DRAINING, WORKING, "pause-limit-passed"),
        (HELD, WORKING, "released"),
        (HELD, SWITCHING, "pull-approved"),
        (HELD, SELF_TEST, "self-test-due"),
        (HELD, ROLLED_BACK, "operator-rolled-back"),
        (SWITCHING, SELF_TEST, "switched"),
        (SELF_TEST, HELD, "self-test-ended"),
        (SELF_TEST, REFUSED, "self-test-failed"),
        (ROLLED_BACK, HELD, "previous-release-installed"),
        (REFUSED, HELD, "previous-release-installed"),
        (WORKING, PAUSED, "pause-set"),
        (PAUSED, WORKING, "pause-cleared"),
    ),
}
BUSY = (RUNNING, GATING)  # a cell or a gate run is in progress for the task
QUIET = (HELD, SWITCHING, SELF_TEST, ROLLED_BACK, REFUSED)  # the machine is at a checkpoint and must stay there


@dataclass
class Snapshot:
    tasks: dict[str, str]
    requests: dict[str, str]
    machine: str
    applying: bool = False  # an apply is in progress


def _no_work_at_a_checkpoint(s: Snapshot, _move) -> bool:
    return not (s.machine in QUIET and any(state in BUSY for state in s.tasks.values()))


def _no_dispatch_unless_working(s: Snapshot, move) -> bool:
    subject, _id, old, new = move
    return not (subject == TASK and old == READY and new == CLAIMED and s.machine != WORKING)


def _no_cell_start_unless_working(s: Snapshot, move) -> bool:
    subject, _id, old, new = move
    return not (subject == TASK and new in BUSY and old not in BUSY and s.machine != WORKING)


def _apply_only_at_a_checkpoint(s: Snapshot, _move) -> bool:
    return not (s.applying and s.machine != HELD)


RULES: tuple[tuple[str, Callable[[Snapshot, tuple], bool]], ...] = (
    ("no-task-runs-while-the-machine-holds-a-checkpoint", _no_work_at_a_checkpoint),
    ("no-task-is-claimed-unless-the-machine-is-working", _no_dispatch_unless_working),
    ("no-cell-or-gate-starts-at-a-checkpoint-or-under-a-pause", _no_cell_start_unless_working),
    ("no-apply-outside-a-held-checkpoint", _apply_only_at_a_checkpoint),
)
NO_SUCH_TRANSITION = "no-such-transition"


class Forbidden(RuntimeError):
    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


def allowed(subject: str, old: str, new: str) -> str:
    """The cause of the transition if the table holds it, else ""."""
    return next((cause for a, b, cause in TRANSITIONS[subject] if (a, b) == (old, new)), "")


@dataclass
class Book:
    """Every state the scheduler tracks. The only way to change one is `move`."""

    ledger: object | None = None
    run: str = "scheduler"
    clock: object | None = None
    tasks: dict[str, str] = field(default_factory=dict)
    requests: dict[str, str] = field(default_factory=dict)
    machine: str = NEW
    applying: bool = False
    reasons: dict[str, str] = field(default_factory=dict)  # why a task is parked, a request refused

    def snapshot(self) -> Snapshot:
        return Snapshot(dict(self.tasks), dict(self.requests), self.machine, self.applying)

    def state(self, subject: str, ident: str = "") -> str:
        return self.machine if subject == MACHINE else (self.tasks if subject == TASK else self.requests).get(ident, NEW)

    def _set(self, subject: str, ident: str, to: str) -> None:
        if subject == MACHINE:
            self.machine = to
        else:
            (self.tasks if subject == TASK else self.requests)[ident] = to

    def log(self, kind: str, **data) -> None:
        if self.ledger is not None:
            at = self.clock.now() if self.clock is not None else None
            self.ledger.append(run=self.run, source=ev.SOURCE_SCHEDULER, kind=kind, at=at, **data)

    def move(self, subject: str, ident: str, to: str, reason: str = "") -> str:
        """Make the transition; Forbidden if the table lacks it or a rule would be broken. Returns its cause."""
        old = self.state(subject, ident)
        cause = allowed(subject, old, to)
        broken = NO_SUCH_TRANSITION if not cause else ""
        if cause:
            self._set(subject, ident, to)
            broken = next((name for name, holds in RULES if not holds(self.snapshot(), (subject, ident, old, to))), "")
            if broken:
                if old == NEW and subject != MACHINE:
                    (self.tasks if subject == TASK else self.requests).pop(ident, None)
                else:
                    self._set(subject, ident, old)
        if broken:
            self.log(ev.KIND_TRANSITION_REFUSED, subject=subject, id=ident, old=old, to=to, code=broken)
            raise Forbidden(broken, f"{subject} {ident or 'machine'}: {old or 'new'} to {to}")
        if reason:
            self.reasons[ident or MACHINE] = reason
        self.log(ev.KIND_TRANSITION, subject=subject, id=ident, old=old, to=to, cause=cause, reason=reason)
        return cause

    def begin_apply(self) -> None:
        self.applying = True
        broken = next((name for name, holds in RULES if not holds(self.snapshot(), (MACHINE, "", self.machine, self.machine))), "")
        if broken:
            self.applying = False
            self.log(ev.KIND_TRANSITION_REFUSED, subject=MACHINE, id="", old=self.machine, to="applying", code=broken)
            raise Forbidden(broken, "an apply needs a held checkpoint")

    def end_apply(self) -> None:
        self.applying = False

    def busy(self) -> list[str]:
        return sorted(t for t, state in self.tasks.items() if state in BUSY)
