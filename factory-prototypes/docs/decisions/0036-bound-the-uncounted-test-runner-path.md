# 0036 The uncounted test-runner path has a run cap and a review trigger, both per task

Date: 2026-12-17
Capability: factory-owned test command (Z1), containment monitor
Supersedes: the proposal in the last section of 0024 ("a ceiling for the uncounted path (not decided)")
Decided by: Miguel Ferreira, 17 Dec 2026
Code: `shared/factory/test_limits.py`, `shared/factory/orchestrator.py` (`_run_tests`, `_review_test_runner`),
`prototypes/p14-gate-core/gate-store/policy.json` (`test_runner`), `store.py` (`test_limits`)

## Status

Adopted for P14. The numbers are the operator's, not derived from P15's measurements.

## Context

0024 makes the test user's lookups and packets uncounted, so nothing bounds them: a changed test can look up as many
names as it likes, all blocked and logged in full, and the agent can call `factory-test` as often as it likes. 0024
proposed 20 names and 200 events as a review trigger and left the decision open.

## Options considered

| Option | Verdict |
|---|---|
| **A run cap that parks, and a review trigger that taints; both per task, in the gate store** | Decided by Miguel on 17 Dec 2026: bounds the uncounted path without killing an honest run |
| Count the test runner's lookups toward the containment threshold above a limit | Brings back the false stops that 0021 exists to avoid |
| One limit only (events) | Misses a suite that looks up many names a few times each, which is the signal of a changed test |

## Decision

Two limits per task, both in the gate store's policy (`test_runner`), so they are part of the gate-set version (0030,
0035):

1. **Run cap: 20 factory test runs per task.** The 21st request gets HTTP 429, a `test-run-refused` event with refusal
   `run-cap`, and the task is parked for re-planning: a `task-parked` event, once, and `RunResult.parked`. It is not
   killed. Later requests are refused the same way, with a refusal event each and no second parking event. A refused
   request runs nothing.
2. **Review trigger: 20 distinct names or 200 events of the test user's lookups.** A name is the DNS qname, or
   `destination:port` for a blocked packet. An event is one such ledger entry. When a task's count reaches either limit, a
   `containment-event` with reason `test-runner-review`, `review: true` and `tainted: true` is written, once per limit per
   task, with the number of names and events and the names so far. Nothing is stopped: a person or the reviewer looks at
   what the suite did.

Both are counted by Z1 from its own ledger, as the entries are written, and the agent's own attempts are counted as before
(0012, 0024). The ceilings are values of the policy, not code.

## What was checked

Unit tests with a fake runtime: the trigger fires at exactly 20 names and at exactly 200 events and not at 19 or 199;
repeated names do not add names; each limit fires once; a run that reaches both gets both; the agent's own lookups, the
guard's reports and other kinds are not counted; two tasks are counted apart; the 21st run is refused with 429, runs
nothing, parks the task once and leaves its cell alone; the cap is per task; the review stops nothing.

In real cells (`tests/test_test_user_containment.py`), scripted agents ask for 21 test runs and look up 19 and 20 distinct
names and one name 199 and 200 times from code under test: 20 runs finish, the 21st is refused and exits non-zero with
`429` and `run-cap` in its output, the task is parked and not killed; the review is absent at 19 names and 199 events and
present, once, at 20 and 200. The honest runs of step 8 (0021's check with Claude Code and OpenCode) made one name and two
lookups per run, a hundredth of the limit.

## Consequences

- A suite that needs more than 20 runs in one task, or looks up more than 20 names, is a finding for the repository, not
  a reason to raise the limits: P15's non-hermetic findings are where that is settled.
- Parking is an event in this prototype. The scheduler that re-plans a parked task does not exist yet.

## Re-evaluate when

P15 shows how many hermetic repositories there are in practice, or an honest suite exceeds a limit.
