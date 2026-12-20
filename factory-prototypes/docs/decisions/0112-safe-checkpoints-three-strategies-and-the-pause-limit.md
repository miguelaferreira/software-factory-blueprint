# 0112 A safe checkpoint is sought when the operator opens the prompt, by one of three strategies, under a pause limit

Date: 2026-12-20
Capability: scheduler (Z1), safe checkpoints, P20 step 3
Code (planned): `prototypes/p20-scheduler/src/p20/{checkpoint,scheduler,workload,simulate}.py`
Relates to: gates doc "Sync before the prompt" (the pause has a limit, a guess of 15 minutes), 0108 (evidence is bound
to the whole release), cost model "three clocks per cell"

## Status

Adopted for P20. Written before the code. Which strategy the design should name is what M1 and M2 are for; this record
fixes the interface and what is measured.

## Context

The gates doc says the factory pauses "at the first safe checkpoint, where no cell is running and no gate run or apply
is in progress", then fetches, asks for the switch and shows the request, and that the pause has a limit of 15
minutes. It does not say how a checkpoint is reached, and it does not say when the factory starts looking for one. If
it starts when the request arrives and holds the checkpoint until a person answers, the factory idles for as long as
the person takes, which can be a day.

## Options considered

For when the checkpoint is sought:

| Option | For | Against |
|---|---|---|
| When the request arrives; hold until the operator answers | The operator never waits | The factory idles for the operator's whole response time |
| When the request arrives; give the checkpoint up after the limit | Bounded idle | The checkpoint is gone when the operator comes; the wait is paid twice |
| **When the operator opens the prompt** | The factory works until someone is there to answer; the limit bounds how long a person waits at a terminal | The operator waits for the drain |

For how it is reached: the three strategies of the brief, all built, behind one interface.

## Decision

1. **A checkpoint** holds when, by Z1's own records and the sandbox runtime's listing, no agent cell runs, no gate run
   is in progress and no apply is in progress. Nothing a cell says is part of that.
2. **What needs one.** Fetching and verifying need none: they touch nothing a cell or a gate reads. Switching the
   installed release, applying a request, a rollback and a self-test need one. A request that brings no switch can be
   shown and signed with no checkpoint; its apply needs one.
3. **When.** The scheduler starts seeking a checkpoint when the operator opens the prompt, or when a self-test is due
   (0116). Until then a parked request costs the factory nothing.
4. **Three strategies** (`checkpoint.py`), one interface: `begin(scheduler)`, `reached(scheduler)`, `cost()`:
   - **drain**: stop dispatching; cells and gate runs in flight finish;
   - **natural gap**: keep dispatching; take the first moment when nothing runs;
   - **stop and requeue**: end running cells at once and put their tasks back to `ready`; the spend thrown away is
     counted from the ledger's readings.
5. **The pause limit** is a policy value, 900 s to start. When it passes without a checkpoint, dispatching resumes,
   the request stays `awaiting-confirmation`, and the operator is told why and what is still running. Stop and requeue
   is then offered to the operator; the scheduler never chooses it for a pull.
6. **A cell cannot hold the factory open.** Each cell has a wall-clock limit from policy (a guess: 45 minutes for a
   builder). A cell past it is killed by Z1 and its task parked (0111). So a drain ends within the limit of the
   longest-running cell, whatever the cell does.
7. **Measured** on the injected clock: for each strategy, the wait from seeking to a checkpoint and the slot-minutes
   idle, over profiles with cell durations around 2, 10, 30 and 60 minutes, 1 to 4 slots, and two loads. One profile
   is repeated on the real clock with real stub cells on both runtimes.
8. **Pausing cells is not built.** Written up in the README: a cell paused under release R1 and resumed under R2 has
   its candidate gated under R2, which 0108 allows (evidence names the release that gated), but the cell's harness,
   image and containment code were R1's, so the 0103 start check would have to be asked again at resume, and a cell
   paused for hours holds its model session and its claim.

## Consequences

- The operator's wait at the terminal is M1's wait. If a drain usually ends inside the limit, the limit is a bound on
  a person's patience, not on the factory's idle time.
- Natural gap is expected to starve on a busy machine with more than one slot. It is built to be measured, not
  because it is likely to win.
- With the wall-clock limit, "limit = longest expected cell plus X" has an upper bound that policy already holds.

## Re-evaluate when

M1 and M2 are in; real builder durations exist (P2, P7); a runtime offers a pause that survives a release switch.
