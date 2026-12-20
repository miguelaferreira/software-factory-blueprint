# 0111 Every event earlier prototypes left to the scheduler has an owner, in a table

Date: 2026-12-20
Capability: scheduler (Z1), parking and re-planning, P20 step 2
Code (planned): `prototypes/p20-scheduler/src/p20/{event_table,planner_stub}.py`
Relates to: 0036 (`task-parked`), 0047 and 0051 (`test-result-tampered`, `inconsistent`), 0049 (`characterisation`
tasks, stale pending tests), the egress design's stops, the cost model's runaway signals

## Status

Adopted for P20. Written before the code. The actions are the simplest that give each event an owner and a test;
none of the numbers is measured here.

## Context

Earlier records end with "the scheduler should" five times. A parked task waits for a re-planner that does not exist
(0036). A `tampered` result is a security event nobody acts on (0051). `characterisation` is a task type "the
scheduler asks for on purpose" (0049). A tainted cell is flagged for review and nothing reviews it (0036, 0047).

## Options considered

| Option | Verdict |
|---|---|
| A handler per event, wherever the event is read | An event with no handler is found by reading all the code |
| **One table, as data: event, condition, action, the task's next state, whether an operator is told** | Chosen. A test asserts that every event kind in the list of events the scheduler must own has a row, and that every row's action exists |
| A rules engine | Nothing here needs one |

## Decision

1. **The table** (`event_table.py`) is a list of rows. The scheduler reads its machine's ledger and applies the first
   row that matches. The rows P20 starts with:

   | Event (source) | Action | Task goes to | Operator told |
   |---|---|---|---|
   | `task-parked`, run cap (0036) | stop dispatching the task; ask the planner to re-plan | `parked(run-cap)`, then `ready` as the planner's new task | no |
   | gate rejection, second time (gates doc: 2, a guess) | ask the planner to re-plan | `parked(rejected-twice)` | no |
   | `containment-event` with `tainted` (0036, 0047) | let the cell end; discard its candidate; requeue once on a fresh cell | `ready`, or `parked(tainted-twice)` | no |
   | `test-integrity-suspect` (`inconsistent`, 0047) | requeue once; a second time is a finding for the repository | `ready`, or `parked(inconsistent)` | no |
   | `test-result-tampered` (0051) | discard the candidate; never requeue the task as it is; stop dispatching tasks of that repository until an operator looks | `parked(tampered)` | yes: a security event |
   | containment stop S3 (the cell was killed at the threshold) | discard; requeue once on a fresh cell | `ready`, or `parked(contained-twice)` | on the second |
   | cell over its wall clock (cost model, three clocks) | kill the cell; ask the planner to split | `parked(wall-clock)` | no |
   | claim expired while its cell runs (the machine slept) | stop the cell; the task is someone else's now | dropped here | no |
   | `red-tests-merged` older than a policy age with no feature task (0049) | write a finding | unchanged | no |
   | a plan asks for a test that passes on the base (0049) | issue it as a `characterisation` task, on purpose | `ready` | no |

2. **Re-planning calls a planner behind an interface.** P20's planner is a stub: for a parked task it returns the
   same task split in two, or "cannot" on the third request (the architecture's bound of three). Its output is data,
   checked against the task schema before it becomes work items.
3. **Humans stay out of routine cycles.** Only the rows marked above, and the cost model's policy events, reach the
   notifier (0113).

## Consequences

- The table is where a later prototype changes behaviour; the handlers are small.
- "Stop dispatching tasks of that repository" after a tampered result is a guess at what a security event should do.
  It is the only row that stops honest work, and it is listed in the report for the design's owner.
- Budget events are in the cost model's table and have no rows here: P20 has no meter.

## Re-evaluate when

P5 measures runaway signals; P19 builds the monitor; a real planner exists.
