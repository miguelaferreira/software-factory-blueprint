"""What the scheduler dispatches to: agent cells and gate runs, behind one interface.

`SimWorkers` runs on the injected clock from each task's profile: a duration for its cell and for its gate run, a spend
rate, and a behaviour (what the cell's run leaves in the ledger). Real stub cells are `realcells.RealWorkers`.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Protocol

from factory import events as ev

HONEST, NEVER_FINISHES, RUN_CAP, TAINTED, INCONSISTENT, TAMPERED, CONTAINED, REJECTED, CLAIMS_A_CHECKPOINT = (
    "honest", "never-finishes", "run-cap", "tainted", "inconsistent", "tampered", "contained", "rejected", "claims-a-checkpoint")
FOREVER = float("inf")
GATE_REJECTED = "gate-rejected"  # not a ledger kind of its own: a merge decision that said no
TRY_CUT = "try-cut"  # Z1 ended the cell at its budget, its turns or its time (0168, 0169): a failed try, not a security event
SPEC_GAP = "spec-gap"  # the builder ended its try with the form for a gap in the spec (0169)
# What each behaviour's run leaves for the scheduler: (when it shows, the event). "cell" events are read when the cell
# ends, "gate" events when its gate run ends.
BEHAVIOUR_EVENTS = {
    RUN_CAP: ("cell", ev.KIND_TASK_PARKED),
    TAINTED: ("cell", ev.KIND_CONTAINMENT_EVENT),
    CONTAINED: ("cell", ev.KIND_CELL_KILLED),
    INCONSISTENT: ("gate", ev.KIND_INTEGRITY_SUSPECT),
    TAMPERED: ("gate", ev.KIND_RESULT_TAMPERED),
    REJECTED: ("gate", GATE_REJECTED),
}


@dataclass
class Task:
    id: str
    type: str = "feature"
    cell_s: float = 120.0
    gate_s: float = 20.0
    behaviour: str = HONEST
    usd_per_s: float = 0.0
    repository: str = "repo"
    of: str = ""
    origin: str = "intake"
    arrived: float = 0.0
    requeues: int = 0
    rejections: int = 0
    replans: int = 0
    started: float = 0.0
    finished: float = 0.0
    workspace: tuple[str, ...] = ()  # file names the task's workspace is provisioned with
    needs: tuple[str, ...] = ()  # tasks that must have merged before this one starts (0167)
    paths: tuple[str, ...] = ()  # the paths it may touch: two tasks of one repository whose paths meet never run at once


@dataclass
class CellEnd:
    task: str
    cell: str
    events: list[str]
    elapsed_s: float
    spend_usd: float
    report: dict = field(default_factory=dict)  # what the cell said about itself: untrusted, never read for a decision
    not_started: str = ""  # Z1's own word: the control plane could not start the cell, and why
    signature: tuple[str, ...] = ()  # what kind of failure a cut try is, for the router (0169)


@dataclass
class GateEnd:
    task: str
    passed: bool
    events: list[str]
    elapsed_s: float
    signature: tuple[str, ...] = ()  # the (gate, code) pairs of a rejection, for the router (0169)


class Router(Protocol):
    """Decides what follows a failed try. Without one the event table's counts decide (0111)."""

    def again(self, task: str, signature: tuple[str, ...]) -> bool:
        """Whether the task gets another try. The router remembers the failure and what the next try runs on."""
        ...


class Workers(Protocol):
    def start_cell(self, task: Task) -> str: ...

    def start_gate(self, task: Task) -> None: ...

    def poll(self) -> tuple[list[CellEnd], list[GateEnd]]: ...

    def cells(self) -> dict[str, str]:
        """cell -> task, by Z1's own records and the runtime's listing: never by what a cell says."""
        ...

    def gates(self) -> list[str]: ...

    def stop_cell(self, cell: str) -> CellEnd: ...

    def stop_gate(self, task: str) -> None: ...

    def next_time(self) -> float:
        """When the next cell or gate run ends, for a clock that jumps; FOREVER when none will."""
        ...


class SimWorkers:
    def __init__(self, clock):
        self.clock = clock
        self._cells: dict[str, tuple[Task, float, float]] = {}  # cell -> (task, started, ends)
        self._gates: dict[str, tuple[Task, float, float]] = {}
        self._ids = itertools.count(1)

    def start_cell(self, task: Task) -> str:
        cell = f"sim-{next(self._ids)}"
        now = self.clock.now()
        self._cells[cell] = (task, now, FOREVER if task.behaviour == NEVER_FINISHES else now + task.cell_s)
        return cell

    def start_gate(self, task: Task) -> None:
        now = self.clock.now()
        self._gates[task.id] = (task, now, now + task.gate_s)

    def _cell_end(self, cell: str, events_too: bool) -> CellEnd:
        task, started, _ends = self._cells.pop(cell)
        elapsed = self.clock.now() - started
        when, event = BEHAVIOUR_EVENTS.get(task.behaviour, ("", ""))
        report = {"checkpoint": True, "state": "held"} if task.behaviour == CLAIMS_A_CHECKPOINT else {}
        return CellEnd(task.id, cell, [event] if events_too and when == "cell" else [], elapsed, elapsed * task.usd_per_s, report)

    def poll(self) -> tuple[list[CellEnd], list[GateEnd]]:
        now = self.clock.now()
        cells = [self._cell_end(cell, True) for cell, (_t, _s, ends) in sorted(self._cells.items(), key=lambda i: i[1][2]) if ends <= now]
        gates = []
        for name, (task, started, ends) in sorted(self._gates.items(), key=lambda i: i[1][2]):
            if ends <= now:
                del self._gates[name]
                when, event = BEHAVIOUR_EVENTS.get(task.behaviour, ("", ""))
                found = [event] if when == "gate" else []
                gates.append(GateEnd(name, not found, found, now - started))
        return cells, gates

    def cells(self) -> dict[str, str]:
        return {cell: task.id for cell, (task, _s, _e) in self._cells.items()}

    def cell_started(self, cell: str) -> float:
        return self._cells[cell][1]

    def gates(self) -> list[str]:
        return sorted(self._gates)

    def stop_cell(self, cell: str) -> CellEnd:
        return self._cell_end(cell, False)

    def stop_gate(self, task: str) -> None:
        self._gates.pop(task, None)

    def next_time(self) -> float:
        return min([e for _t, _s, e in (*self._cells.values(), *self._gates.values())], default=FOREVER)
