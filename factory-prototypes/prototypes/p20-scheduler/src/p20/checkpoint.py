"""Three ways to reach a safe checkpoint, behind one interface (0112 point 4).

A checkpoint holds when no agent cell runs, no gate run is in progress and no apply is in progress, by the workers'
own listing and the scheduler's book: `Scheduler.at_checkpoint`. A strategy only decides what the scheduler does
while it waits for that.
"""

from __future__ import annotations

from factory import events as ev
from p20 import states as st

DRAIN, NATURAL_GAP, STOP_AND_REQUEUE = "drain", "natural-gap", "stop-and-requeue"


class Drain:
    """Stop dispatching; cells and gate runs in flight finish."""

    name = DRAIN
    dispatches = False

    def begin(self, scheduler) -> None:
        if scheduler.book.machine == st.WORKING and not scheduler.at_checkpoint():
            scheduler.book.move(st.MACHINE, "", st.DRAINING)


class NaturalGap:
    """Keep dispatching; take the first moment when nothing runs."""

    name = NATURAL_GAP
    dispatches = True

    def begin(self, scheduler) -> None:
        pass


class StopAndRequeue:
    """End running cells and gate runs at once and put their tasks back; count what the cells had spent."""

    name = STOP_AND_REQUEUE
    dispatches = False

    def begin(self, scheduler) -> None:
        discarded, seconds = 0.0, 0.0
        for cell, task in sorted(scheduler.workers.cells().items()):
            end = scheduler.workers.stop_cell(cell)
            discarded, seconds = discarded + end.spend_usd, seconds + end.elapsed_s
            scheduler.requeue(task, "stopped-for-a-checkpoint", count=False)
        for task in scheduler.workers.gates():
            scheduler.workers.stop_gate(task)
            scheduler.requeue(task, "stopped-for-a-checkpoint", count=False)
        scheduler.seeking.discarded_usd, scheduler.seeking.discarded_cell_s = discarded, seconds
        scheduler.book.log(ev.KIND_SPEND_DISCARDED, usd=round(discarded, 4), cell_s=round(seconds, 1))


STRATEGIES = {DRAIN: Drain, NATURAL_GAP: NaturalGap, STOP_AND_REQUEUE: StopAndRequeue}
