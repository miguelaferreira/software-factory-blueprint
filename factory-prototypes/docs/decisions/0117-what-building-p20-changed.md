# 0117 What building P20 changed in records 0109 to 0116

Date: 2026-12-20
Capability: scheduler (Z1), P20
Amends: 0109 point 8, 0110 points 5 and 6, 0113 points 2 and 3, 0114 points 5, 10 and 11, 0115 point 5, 0116 points 1 and 3
Code: `prototypes/p20-scheduler/src/p20/`, `adapters/work_state/`, `adapters/notifier/`, `host/p20/`

## Status

Adopted for P20. Written after the build and a rehearsal of the operator session with software keys, before the
recorded measurements. Records 0109 to 0116 were written before the code and stand as they are; this one says where
the code differs and why.

## Context

Building and rehearsing turned up places where the earlier records were wrong, silent or too simple. None changes a
decided rule. Two are findings for the design's owner (points 3 and 7).

## Options considered

For each point the choice was between editing the earlier record (records are not edited), leaving the difference
unwritten, and one record that lists them. For point 3 the alternatives are in the point itself.

## Decision

1. **A reader skips a routine's bad commit; the hook refuses it** (0110 point 5). `fold` has two modes. The hook is
   strict. A scheduler ignores, whole, a routine-signed commit that breaks a rule and lists it, so a stolen routine
   key cannot make the work state unreadable on a host without hooks. A scheduler writer's bad commit still gives no
   state. A routine's `last.json` (its inputs' hash and next due time) is bookkeeping: allowed to change, never read
   as a note.
2. **The scheduler fetches the confirmation state itself, and shows its operator what their inbox holds** (0113,
   0114 point 2). 0114 had only the operator's command fetch. A second factory would then never learn of a request.
   Every `work_fetch_s` the scheduler fetches both repositories, tracks requests, and shows its own operator every
   inbox entry of theirs it has not shown, whoever wrote it (this machine, another factory, the reminder routine).
   A pull that waits and a pull that was refused are each told once.
3. **A request can be shown from a machine that refused the active release** (0114 point 11). After a failed
   self-test the active release is one the machine will not run, and every later request, including the one that
   replaces it, is built on it. "Sync before the prompt" as written would never show that request. Options: ask the
   operator to switch to the failed release again (a circle); let them sign blind from another machine (none may
   pass); **show the request from the release the machine runs, with a line that says so** (chosen). The gates doc
   does not cover this case.
4. **A rebuilt request covers store-only releases too, and only requests this machine proposed** (0114 point 10).
   The machine keeps the list of what it proposed in `machine.json`. A request another factory proposed is that
   factory's to rebuild.
5. **One ledger per process** (0109). The scheduler and the operator's command are two processes on one machine and
   a hash chain has one writer. The pull approval and the keep are in the command's ledger, the switch and the
   self-test in the scheduler's. Reading "what happened" on a machine means reading both.
6. **A blocking flow is not sleep** (0109 point 8). The self-test, the switch and the apply block the loop for a
   minute or more; the tick time is reset after each, or the next tick reports a sleep that did not happen.
7. **A self-test needs the machine's sandbox ports** (0116 point 1). The self-test starts a control plane of its
   own from the installed copy; the scheduler's control plane holds the same host ports. The scheduler closes its
   own before a self-test and opens a new one after. Two factories on one Mac cannot both run cells, so the second
   factory of the operator session runs simulated cells and a `host-only` self-test (the corpus subset, no cell).
   For the design: a control plane's ports belong to the machine, and the self-test and normal work take turns on
   them, which is one more reason they cannot be mixed.
8. **The short flow is the default after a switch** (0116 point 1). The whole flow takes longer than a switch can
   wait (M8). After a switch the scheduler runs the readings (one real cell, one real gate run, the verifier, 23
   corpus rows, about 75 s); the whole flow is for a nightly run. A failed self-test is, in the short flow: the
   honest candidate did not pass, or a corpus row got through.
9. **A routine that has never written has nowhere to remember its inputs** (0115 point 5). It exits in its first
   step only once it has a `last.json`; until then it computes what is due, which reads the tip once and is cheap.
10. **Two clocks.** The confirmation state's hook compares commit times with its host's real clock (0089), so P18's
    side of every test runs on the real clock. The work state, the scheduler and the routines run on the injected
    one. Reminders and expiry are therefore tested on the injected clock; a request's own expiry is not.
11. **The inbox may hold more operators than `waiting` lists** (0113 point 3). A scheduler that finds a needed
    operator without an entry adds the entry; the `waiting` record, written once, is not changed. The reminder
    routine reminds the operators `waiting` lists, so an operator added later is reminded by their own machine only.
12. **What git says to the writer that lost a race** is more than "not a fast-forward": two pushes inside the same
    moment give "incorrect old value provided". Both are a lost claim. Found by the rehearsal, where it stopped a
    scheduler.

## Consequences

- Point 3 is the only place where P20 shows a request to a machine that is not on the active release.
- Point 7 means M1's real-clock run and the operator session measure one factory's cells, not two.
- The rehearsal with software keys is a test of the driver. Its timings are not an operator's.

## Re-evaluate when

The operator session has run with real keys; a second machine is available; P9 picks a host.
