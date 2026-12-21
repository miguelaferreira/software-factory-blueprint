# 0114 Each machine runs an installed release; a pull is verified by it, approved locally, and can be rolled back one step

Date: 2026-12-20
Capability: sync before the prompt, pull approval, rollback (Z1), P20 step 5
Code (planned): `prototypes/p20-scheduler/src/p20/{sync,installed,cli}.py`
Relates to: gates doc "Sync before the prompt" (five rules), 0094 (the start check), 0095 and 0102 (rollback in the
state, by the monitor's signal), 0100 (`checkout_of`), 0104

## Status

Adopted for P20. Written before the code.

## Context

The five rules speak of "the release now in force, from its installed copy" on a machine, of an operator who declines
and "stays on their current release", and of a rollback that is "local". P18 has one notion of what is in force: the
active release in the state repository, for everyone. It has no installed copy, and its rollback is a record in the
shared state that moves everyone (0095), triggered by a monitor's signal, which the decision of 19 Dec rules out for
a factory that still works.

So P20 needs a second pointer: what this machine runs. The shared state says which releases are confirmed; the machine
says which confirmed release it has switched to.

## Options considered

| Option | For | Against |
|---|---|---|
| Keep one pointer; a local rollback writes 0095's rollback record | Nothing new | Moves every operator, which the rule says is a revocation's job; needs the monitor's signal |
| **A machine pointer beside the shared one: `installed/<release>/` copies and `machine.json` naming the current and the previous release** | Declining, switching and rolling back are local and need no commit | A machine behind the active release cannot merge: the remote's hook wants the active gate set (0094). That is "requests wait for them", applied to merges too |
| Git worktrees of the factory repository per release | Cheap copies | A release is a tree of bytes in the state, not a commit of the factory repository |

## Decision

1. **The installed copy.** `installed/<release>/` is a factory folder made by P18's `checkout_of` from the release's
   bytes in the verified state. `machine.json` names `current`, `previous` and how `current` was reached. It is a
   local file: consistency.
2. **Fetch without use.** The scheduler fetches the confirmation state into a side ref. Once that history is verified
   (point 4) and is not behind the highest tip seen (point 3), the ref this machine's readers use moves to it: the
   machine then knows what is confirmed, which requests wait and who signed. What the machine *runs* is the machine
   pointer of point 1, which a fetch never moves. Fetching needs no checkpoint.
3. **Highest tip seen.** `seen.json` records, per ref, the highest tip this machine accepted. A fetched tip that is
   not that tip or a descendant of it is refused (`tip-went-back`, `history-rewritten`) and the operator is told. A
   host that serves an older tip, or hides a revocation this machine already saw, is caught by this. A host that
   withholds a revocation from a machine that never saw it is not: nothing local can know. That stays open.
4. **Verified by the release in force.** The fetched history is walked by `p18.state.walk` run in a subprocess whose
   only import path is the installed copy of the current release. A history that does not verify is refused with the
   verifier's code, nothing is switched, and the operator is told.
5. **What a pull brings.** Every release that became active between the machine's current release and the fetched
   tip, each with who confirmed it and its semantic diff against the one before (P18's differ, from the installed
   copy). A release whose base is not this machine's chain (the activation it replaced is not the machine's current
   release or one of the pulled ones) is refused.
6. **Approval is a ledger entry** (`pull-approved` or `pull-declined`, with the releases and the operator's id), not a
   signature. Declined: the machine stays; requests whose base is newer are listed as waiting for this operator.
7. **The switch** needs a checkpoint (0112). The machine becomes `switching`: the new release is installed, the gate
   store is installed from it, `previous` becomes the old `current`. Until then the machine's gate store is not the
   active release's, so its gate runs are refused by 0094's start check.
8. **After the switch** the self-test flow runs (0116). A failed self-test: the machine goes back to `previous`
   on its own, the release is recorded as refused on this machine (`release-refused`), and the operator is told.
   Otherwise the before/after readings are shown and the operator keeps the release or rolls back.
9. **Local rollback** is one step: to `previous`, if it is still confirmed and not revoked in the verified state.
   After it `previous` is empty, so a second rollback has no target. It is started only by the operator's command.
   No argument or file carries a regression signal into it.
10. **A moved base.** If the switch changes the control state's base, a waiting request built on the old base cannot
    be signed (P18's verifier refuses it). Z1 rebuilds it from the same candidate against the new base, with a new
    replay where one is needed, and parks the new one; the old one is left to lapse.
11. **Before any signature** `factory confirm` runs this sync. A checkout behind the fetched tip gets the pull
    prompt first; if the operator declines, a request built on the newer base is not shown.

## Consequences

- A machine that declined or rolled back runs cells but cannot merge until it catches up. Reported: the gates doc
  does not say what a machine behind the active release may still do.
- Z1's own running code is not switched: the installed copy is what the verifier subprocess, the self-test and the
  health readings run from. Running the scheduler itself from the installed copy is not built.
- 0095's automatic rollback stays in P18's code and is not called by P20.
- `seen.json` and `machine.json` are files a process with the operator's rights can edit. What such a process gains
  is a machine on an older confirmed release, or one that accepts an older tip; it gains no unconfirmed release.

## Re-evaluate when

Z1 runs from an installed release; signed checkpoints exist (they would bound what a withheld revocation can hide);
P9 picks a host with an audit log of ref updates.
