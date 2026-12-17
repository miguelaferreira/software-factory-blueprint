# 0032 Nothing the test command starts may outlive it: Z1 reaps the test user from outside and fences the uncounted path in time

Date: 2026-12-17
Capability: factory-owned test command (Z1, cell), containment monitor
Builds on: 0024, 0031
Code: `shared/factory/test_window.py`, `shared/factory/orchestrator.py` (`_run_tests`, `_stop_for_test_user`),
`shared/factory/dnssink.py`, `shared/factory/broker.py`, `shared/factory/cell_inspection.py`

## Status

Adopted for P14. Review finding H2 of 17 Dec 2026.

## Context

`timeout -k` kills the command's child. It does not kill a process that detaches (`setsid`, a double fork, `nohup`), and
`container exec` returning does not stop one either. Agent-written code could leave a uid 1001 process running after
`factory-test` returned. Every lookup it made for the rest of the task would go to the uncounted sink: the agent plants
the code once and calls `factory-test` once, and the threshold is off for the whole run.

## Options considered

| Option | Verdict |
|---|---|
| **Kill by uid from outside after every run, check, and fence the uncounted path in time** | Chosen: simple, does not depend on the command's cooperation, and the check is Z1's |
| Rely on `timeout -k` | Kills the command's own children only; a detached process survives (the finding) |
| Run the command in its own process group or cgroup and kill that | Cannot miss a process, but the runtime's exec offers neither; see "Re-evaluate when" |
| Count every test-runner entry after the run as the agent's | Right in effect and implemented as the fence in item 2; it is a second line, because it catches the lookups only after they happened |

## Decision

1. **Reap after every run, from outside.** `test_window.reap` runs, as root through the runtime's exec, a script that
   kills every process of uid 1001 (`pkill -KILL -U 1001 -u 1001`) and then looks for any that is left and is not a
   zombie (a killed process whose parent does not wait for it stays in the table). It retries five times for a fork that
   raced the kill. A script that does not finish, a survivor, or a failure to ask is a failure. On failure Z1 writes a
   `containment-event` with reason `test-user-survived-the-run`, tainted, and stops the cell.
2. **A window per run.** `TestWindows` is open from before `test-run-started` until the reap has returned, plus a grace of
   3 s for a guard report of a packet sent inside the run that reaches the broker a moment after it. A test-runner entry
   for a run outside every window is not the test runner's: the DNS sink and the broker write it as source `cell-guard`,
   counted, flagged `outside_test_window`, and Z1 stops the run (containment event, reason `test-runner-outside-a-run`,
   tainted). The grace is sound because the reap has already shown that no process of the test user is alive.
3. **The inspection says what is alive.** `cell_inspection` now records each process's state, so a check can tell a
   survivor from a zombie.

## What was checked

`testcode:detach` plants four tests that each leave a process looking names up every quarter second: a `setsid` daemon, a
double-forked child, a `nohup` shell loop, and a daemon that keeps the command's output pipe open. All four ran inside the
window (their names are in the ledger as `test-runner`, uncounted), the run returned normally, the factory's inspection
after the run found no live process of the test user, and no test-runner entry fell outside the window. With the reap
disabled the same test fails twice: processes survive the run and their lookups are written as `cell-guard` entries
flagged `outside_test_window`. The window logic, the reap script and the control plane's handling of a survivor are unit
tests with a fake runtime.

The daemon that holds the output pipe did not stall the run: the exec returned when the command did.

## Also changed

The DNS sink now writes the ledger entry before it answers. The second-sink unit test had failed 1 run in 6 on Linux
because the test read the ledger after the answer, before the entry. That race came from P1; with the entry first, a
killed cell cannot have been answered for a name the ledger lacks.

## Consequences

- A test run costs one extra exec (about 0.1 s).
- A legitimate daemon started by a suite (a database, a local server) is killed at the end of the run. It could never
  have been trusted past it; a repository that needs one starts it in the test command.

## Re-evaluate when

A repository's suite needs a service that outlives a single `factory-test` call, or the runtime offers a way to run the
command in its own process group or cgroup, which would replace the kill-by-uid with one that cannot miss a process.
