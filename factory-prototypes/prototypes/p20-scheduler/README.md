# P20: factory scheduler

Throwaway. It exists to replace the design's guesses about the scheduler with measurements and to
try the alternatives before the design picks one. Decision records 0109 to 0117. No model was
called: every agent is P1's scripted stub or a simulated cell, and the planner is a stub.

**What it is.** One Z1 process per operator machine that claims tasks and dispatches cells, tracks
every task, request and the machine itself in states whose transitions and rules are data, seeks a
safe checkpoint when an operator opens a prompt, tells operators what waits, pulls and verifies
newer confirmed releases, switches to them on the operator's approval, self-tests alone, and rolls
back one step when the operator says so. Three remote routines write notes that schedulers check.

**Where it departs from the brief** (each is a decision record, and each is in the report):

- Claims, the operators' inbox, the pause file and routine output live in a *work-state
  repository* beside P18's confirmation state, not in it (0110). P18's state has a closed layout,
  a verifier on every commit, and a writer whose commit can roll the active release back; a
  routine key in there would need a scope rule inside the verifier. In a second repository the
  routine key cannot confirm, apply, roll back or revoke by construction.
- A checkpoint is sought when the operator opens the prompt, not when the request arrives (0112).
  Otherwise the factory idles for as long as a person takes to come.
- Fetching and verifying need no checkpoint; only a switch, an apply, a rollback and a self-test
  do (0114).
- The gate phase of a task is a timer in the workload runs; real gates are timed by the health
  readings. The second factory of the operator session runs simulated cells, because two control
  planes cannot share one Mac's host ports.

## Guesses tested

| Id | Guess | Answer | Measurement |
|---|---|---|---|
| H1 | A safe checkpoint comes within 15 minutes | RESULT-H1 | M1 |
| H2 | Draining is the right way; killing or pausing costs more | RESULT-H2 | M1, M2 |
| H3 | Asking an operator costs little time per request | RESULT-H3 | M3 |
| H4 | A notification can carry nothing an attacker can use and still say what to run | RESULT-H4 | M3, corpus 34 |
| H5 | A second factory can sign through the shared state alone | RESULT-H5 | M5 |
| H6 | Pull, verify and switch take a few minutes; the approval adds little | RESULT-H6 | M6 |
| H7 | Before/after readings can tell "performs worse" from noise on one Mac | RESULT-H7 | M7 |
| H8 | Self-tests kept apart fit into idle time without delaying work | RESULT-H8 | M8 |
| H9 | Scheduled runs fire close to schedule and bill few minutes | Not in P20: left to P6 | none |
| H10 | Routines can write state without weakening the one-writer state repository | RESULT-H10 | corpus 37, 0115 |
| H11 | "A request waits" reaches only real requests | RESULT-H11 | corpus 34, M4 |

## How it works

| Part | Where | Record |
|---|---|---|
| States, transitions and rules as data; `Book.move` refuses what the tables lack | `src/p20/states.py` | 0109 |
| The loop: slots, dispatch, events, checkpoints, reminders, sleep | `src/p20/scheduler.py` | 0109 |
| Work state: layout, record rules, the fold; hook and adapter | `src/p20/work.py`, `workstore.py`, `adapters/work_state/` | 0110 |
| The table of events and the stub planner | `src/p20/event_table.py`, `planner_stub.py` | 0111 |
| Three checkpoint strategies | `src/p20/checkpoint.py` | 0112 |
| Notices of four fixed fields; two channels | `src/p20/notify.py`, `adapters/notifier/` | 0113 |
| Fetch, installed verifier, pull approval, switch, local rollback, rebuild | `src/p20/sync.py` | 0114 |
| The operator's command: sync, typed code, one touch | `src/p20/session.py`, `cli.py`, `control.py` | 0113, 0114 |
| Three routines, one workflow | `src/p20/routines.py`, `workflows/routines.yml` | 0115 |
| Self-test flow and health readings | `src/p20/selftest.py`, `readings.py` | 0116 |
| Workload simulation, real stub cells, measurements | `src/p20/simulate.py`, `realcells.py`, `measure.py` | 0112 |

The prompt order (0113): the operator starts `factory confirm <code>` themselves; the command
syncs, shows what a pull brings and asks for the switch, shows the request, asks for the request's
short code to be typed, says "one touch", and asks the key once. The scheduler has no code path to
a key.

## How to run

    make p20                  # everything that needs no operator: unit suite (corpus 32-41, controls),
                              # the rows that need real cells, M1/M2/M8 simulations, core size
    make p20-cells RUNTIME=podman
    make p20-real-profile RUNTIME=apple-container   # M1 on the real clock, about 30 minutes
    make p20-health RUNTIME=apple-container         # M7, about half an hour
    make p20-self-test RUNTIME=apple-container      # M8: the whole self-test flow once, capped at 30 minutes
    make p20-operator         # lists the operator steps; each script has --dry-run

Operator steps (scripts in `host/p20/`, never run by a suite or an agent):
`notification-permission.sh`, `create-second-key.sh`, `operator-session.sh`,
`create-scratch-repository.sh`, `run-workflow.sh`, and `launchd-agent.sh` (the design's form of the
process; not needed for any measurement).

RESULTS-SECTION
