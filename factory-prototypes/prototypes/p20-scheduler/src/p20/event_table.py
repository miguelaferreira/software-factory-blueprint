"""What the scheduler does with each event earlier prototypes left to it (0111): one table, as data.

A row: the event, the action, the reason a task is parked with, the limit that turns "requeue" into "park", and
whether an operator is told. `OWNED` is every event the scheduler must have a row for; a test compares the two.
"""

from __future__ import annotations

from dataclasses import dataclass

from factory import events as ev
from p20.workers import GATE_REJECTED, SPEC_GAP, TRY_CUT

REPLAN, REQUEUE_THEN_PARK, PARK_AND_STOP_REPOSITORY, KILL_AND_REPLAN, DROP, FINDING, ISSUE, PARK = (
    "replan", "requeue-then-park", "park-and-stop-the-repository", "kill-and-replan", "drop", "finding", "issue-characterisation", "park")
ACTIONS = (REPLAN, REQUEUE_THEN_PARK, PARK_AND_STOP_REPOSITORY, KILL_AND_REPLAN, DROP, FINDING, ISSUE, PARK)
PLAN_ASKS_FOR_A_PASSING_TEST = "plan-asks-for-a-test-that-passes-on-the-base"  # 0049: from the planner's output, not the ledger


# Why a task is parked: the `reason` of its row, and what `Book.reasons` holds for it.
(PARKED_RUN_CAP, PARKED_REJECTED_TWICE, PARKED_TAINTED_TWICE, PARKED_INCONSISTENT, PARKED_TAMPERED, PARKED_CONTAINED_TWICE,
 PARKED_WALL_CLOCK) = ("run-cap", "rejected-twice", "tainted-twice", "inconsistent", "tampered", "contained-twice", "wall-clock")
PARKED_TRIES_CUT, PARKED_SPEC_GAP = "tries-cut", "spec-gap"


@dataclass(frozen=True)
class Row:
    event: str
    action: str
    reason: str = ""  # parked(<reason>)
    tell: str = ""  # a notice kind from work.NOTICE_KINDS, or "" (humans stay out of routine cycles)
    record: str = ""


ROWS: tuple[Row, ...] = (
    Row(ev.KIND_TASK_PARKED, REPLAN, PARKED_RUN_CAP, record="0036"),
    Row(GATE_REJECTED, REQUEUE_THEN_PARK, PARKED_REJECTED_TWICE, record="gates doc, what happens after a block"),
    Row(TRY_CUT, REQUEUE_THEN_PARK, PARKED_TRIES_CUT, record="0168, 0169"),
    Row(SPEC_GAP, PARK, PARKED_SPEC_GAP, record="0169"),
    Row(ev.KIND_CONTAINMENT_EVENT, REQUEUE_THEN_PARK, PARKED_TAINTED_TWICE, record="0036, 0047"),
    Row(ev.KIND_INTEGRITY_SUSPECT, REQUEUE_THEN_PARK, PARKED_INCONSISTENT, record="0047"),
    Row(ev.KIND_RESULT_TAMPERED, PARK_AND_STOP_REPOSITORY, PARKED_TAMPERED, tell="result-tampered", record="0051"),
    Row(ev.KIND_CELL_KILLED, REQUEUE_THEN_PARK, PARKED_CONTAINED_TWICE, tell="containment-twice", record="egress design, S3"),
    Row(ev.KIND_CELL_OVER_WALL_CLOCK, KILL_AND_REPLAN, PARKED_WALL_CLOCK, record="cost model, three clocks"),
    Row(ev.KIND_CLAIM_EXPIRED, DROP, record="0110"),
    Row(ev.KIND_RED_TESTS_MERGED, FINDING, record="0049"),
    Row(PLAN_ASKS_FOR_A_PASSING_TEST, ISSUE, record="0049"),
)
OWNED = (ev.KIND_TASK_PARKED, GATE_REJECTED, TRY_CUT, SPEC_GAP, ev.KIND_CONTAINMENT_EVENT, ev.KIND_INTEGRITY_SUSPECT, ev.KIND_RESULT_TAMPERED,
         ev.KIND_CELL_KILLED, ev.KIND_CELL_OVER_WALL_CLOCK, ev.KIND_CLAIM_EXPIRED, ev.KIND_RED_TESTS_MERGED, PLAN_ASKS_FOR_A_PASSING_TEST)


NO_ROW = Row("", "")  # what an event nobody owns gets: no event, no action


def row_for(event: str) -> Row:
    return next((row for row in ROWS if row.event == event), NO_ROW)
