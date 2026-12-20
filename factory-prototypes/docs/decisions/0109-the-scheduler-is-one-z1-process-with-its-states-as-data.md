# 0109 The scheduler is one Z1 process per machine; its states and transitions are data

Date: 2026-12-20
Capability: scheduler (Z1), P20 step 1
Code (planned): `prototypes/p20-scheduler/src/p20/{states,scheduler,clock,policy}.py`, `host/p20/launchd-agent.sh`
Relates to: 0093 and P18's M1 (a background job can raise the Touch ID prompt), 0104 (the missing "awaiting
confirmation" state)

## Status

Adopted for P20. Written before the code. P20 is throwaway: where no measurement decides, the simplest form is built.

## Context

Nothing in the factory decides when work runs. Six decided rules need a place that knows what is running: the
awaiting-confirmation state, the second operator, sync before the prompt, local rollback, self-tests kept apart, and
remote routines. The scheduler has to say, at any moment, whether a cell, a gate run or an apply is in progress, and
the corpus has to be able to check that a forbidden combination (a self-test while a task runs) cannot be reached.

On macOS the process has to post a notification, which needs the user's GUI session, and it must not make P18's
finding worse: a process outside the GUI session raised the Touch ID prompt and got a signature when the operator
touched.

## Options considered

For the states:

| Option | Verdict |
|---|---|
| States implied by the code's control flow | Nothing for the corpus to check; a forbidden combination is found only by hitting it |
| One flat state per task | A drain or a self-test is a state of the machine, not of a task |
| **Three small tables (task, request, machine), each a list of `(from, to, cause)`, and a list of rules over a snapshot of all three** | Chosen. A transition that is not in a table raises; a rule that a snapshot breaks raises; the corpus walks both |

For where the process runs:

| Option | For | Against |
|---|---|---|
| **A launchd agent in the user's GUI session (`Aqua`), started at login** | Can post notifications; restarts after a crash; one per logged-in operator | Sleeps with the Mac; shares the session with the key's prompt |
| A launchd daemon or a `Background` session agent | Survives logout | Cannot post a notification; P18 measured that a job there can still raise the prompt, so nothing is gained |
| A login item (an app) | Same session as the agent | Needs an app bundle; nothing an agent lacks |
| A terminal process | Nothing to install | Dies with the terminal; the operator must remember to start it |

## Decision

1. **One scheduler process per operator machine**, Z1, deterministic, no model in its decision path. It owns all task
   state on that machine and is the only code that dispatches a cell, starts a gate run, switches a release or starts a
   self-test.
2. **States.** Task: `ready`, `claimed`, `running`, `gating`, `done`, `parked` (with a reason). Request:
   `awaiting-confirmation`, `awaiting-second-operator`, `applied`, `rejected`, `expired`, `lapsed`, `refused`. Machine:
   `working`, `draining`, `held` (at a checkpoint), `switching`, `self-test`, `rolled-back`, `refused`, `paused`.
3. **Transitions are data** (`states.py`): one table per subject. `Machine.move(subject, id, to, cause)` refuses a
   transition the table does not hold and writes a typed ledger event for one it does.
4. **Rules are data too**: each is a name and a predicate over a snapshot (every task's state, every request's, the
   machine's). At least: no task `running` or `gating` while the machine is `held`, `switching` or `self-test`; no
   task leaves `ready` while the machine is not `working`; a request is `applied` only from a state with every
   signature; `rolled-back` and `refused` are reached only from `self-test` or `held`. The rules are checked after
   every move; a broken rule raises and the move is undone.
5. **The clock is an input** (`clock.py`): `now()` and `wait_until()`. The simulated clock jumps to the next event.
   Nothing in the scheduler reads the system clock itself.
6. **Where it runs.** The design is a launchd agent in the GUI session. P20 runs the same entry point from a terminal
   for its measurements and ships the agent's property list as an operator script with a dry run; it is not installed
   by any automated step.
7. **The scheduler never asks a key for anything.** It holds no key handle and has no code path to
   `adapters/presence`. Signing happens only in the factory command the operator starts in a terminal (0113). That
   does not stop another process from raising the prompt; it means a prompt that appears while only the scheduler is
   running is never the factory's.
8. **Sleep.** The process is suspended with the machine. On every tick it compares its own clock with the time of the
   last tick; a gap longer than a policy value (guess: 60 s) is logged as `machine-slept`, and everything due in the
   gap (reminders, claim renewals, the pause limit) is recomputed from the times in the records, not from counted
   ticks. Reminders while every machine sleeps are a remote routine's (0115).

## Consequences

- The scheduler's state lives in its memory and the ledger. A file in a workspace or a cell's report never feeds it.
- A crash loses the in-memory state. P20 rebuilds it from the work-state repository (claims) and treats cells it finds
  running under its label as lost: it stops them and requeues their tasks. Recovery beyond that is not built.
- The agent shares the GUI session with the key's prompt. Running elsewhere would not help (P18's M1).

## Re-evaluate when

A second kind of machine (a headless runner at L2) needs the scheduler; the operator session shows that sleep loses
something the records cannot restore.
