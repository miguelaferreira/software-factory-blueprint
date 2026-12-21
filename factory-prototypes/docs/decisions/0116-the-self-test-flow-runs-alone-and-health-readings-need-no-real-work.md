# 0116 The self-test flow runs alone at a checkpoint, and "performs worse" is read from readings that need no real work

Date: 2026-12-20
Capability: self-test and validation flows, health readings (Z1), P20 steps 7 and 8
Code (planned): `prototypes/p20-scheduler/src/p20/{selftest,readings}.py`
Relates to: gates doc "The operator can roll back", "Live health signals"; Miguel, 20 Dec (self-tests never mixed
into normal work; decoys and canaries only in self-test runs); 0100 (`checkout_of`), 0114

## Status

Adopted for P20. Written before the code. The list of readings is a first guess; M7 says which of them show anything.

## Context

After a switch the factory "runs its self-test flow on its own, outside normal work, and keeps health readings from
before and after". The gates doc does not say what the flow is, when else it runs, or what "performs worse" is read
from. Its live health signals (escape rate, false-block rate, acceptance) need real tasks over days; a decision to
keep or roll back a release is wanted within the hour.

## Options considered

For when a self-test may run:

| Option | Verdict |
|---|---|
| In a spare slot beside normal work | Ruled out by the decision of 20 Dec; a decoy could be read by a task, and the readings would measure the neighbours |
| **Only while the scheduler holds a checkpoint and dispatches nothing** | Chosen. A rule in 0109's table, not a convention |

For when it is scheduled: after every switch (always), and one of nightly, on an empty queue, or on a routine's note.
All three are built as policy values and M8 measures what each delays.

For the readings:

| Option | Verdict |
|---|---|
| Quality of real work (acceptance rate, cost per accepted change) | What matters, and not readable from a prototype's runs or within an hour |
| **Timings and counts of fixed, scripted work, run from the release's own copy** | Chosen. They show a broken or slower factory; they say nothing about a factory that gates worse |

## Decision

1. **The self-test flow** is the factory's own suites for the installed release, run from its installed copy (0114):
   the P1 stub suite, the P14, P15 and P18 corpora, then the readings. The scheduler runs it in the machine state
   `self-test`, which 0109's rules allow only with no task `running` or `gating`, and during which nothing is
   dispatched. A run stops at a cap (30 minutes in P20) and reports what it did not reach.
2. **Decoys and canaries** are created by the self-test's own cells and exist only in them. The scheduler's task
   workspaces are provisioned without them, and a rule checks that no workspace of a normal task holds a file from
   the self-test's list.
3. **Readings** (`readings.py`), each a number with its unit, taken by scripted work with no model call:
   cell start time; gate run time per gate for one fixed honest candidate; the stub suite's pass count; the corpus
   result (rows stopped, rows through); the time of one cached-miss verifier walk over a fixed history; the time of
   one replay row.
4. **Spread first.** A reading means something only against its spread on the same release and machine. The
   comparison shown to the operator gives, per reading, before, after, and the spread of the last runs on the
   release before; a reading is marked only when it is outside that spread. Counts (suite, corpus) are marked on
   any change.
5. **Who decides.** A failed self-test (a suite fails, a corpus row gets through) refuses the release on this
   machine, automatically (0114 point 8). A marked reading decides nothing: it is shown, and the operator keeps or
   rolls back.
6. **A self-test leaves a record** in the work state (`selftests/<release>/<n>.json`: machine, time, result, how
   long), which the `self-test-due` routine reads (0115).
7. **Not read here, and said so:** whether the new release accepts worse changes. That needs the gate escape rate and
   the seeded-defect catch rate on real or golden tasks (P19, P21), over more runs than a switch can wait for.

## Consequences

- A rollback decision made from these readings is about a factory that is broken or slow. A release that weakens a
  gate without breaking anything passes them; the corpus replay at confirmation (0092) is what covers that.
- The whole flow is long (M8). If it holds the factory for most of an hour after every switch, a shorter post-switch
  flow and a full nightly one is the likely split; the record does not decide it before the measurement.

## Re-evaluate when

M7 and M8 are in; P19 gives live signals; P21 gives a golden task set short enough to run after a switch.
