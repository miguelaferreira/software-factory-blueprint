# 0110 Claims, the inbox and routine output live in a work-state repository beside the confirmation state

Date: 2026-12-20
Capability: shared factory state (Z1), task claims, P20 steps 2, 4 and 6
Code (planned): `prototypes/p20-scheduler/src/p20/work.py`, `adapters/work_state/interface.py`,
`adapters/work_state/local_bare/{adapter,pre_receive}.py`
Relates to: 0089 (the confirmation state: one branch, a fixed layout, records only added, commits near the host's
clock), 0104 (`state_writers`), 0029

## Status

Adopted for P20. Written before the code. It departs from the brief's wording ("claim by commit to the state
repository", "a file in the factory state repository"): see the context.

## Context

The architecture and the cost model put claims, budget holds, work items, the pause file and routine output in "the
shared state repository". P18 then built a state repository (0089) with rules those uses do not fit:

- its layout is closed: a path outside it is refused, by the hook and by every reader;
- every commit is checked by the whole verifier and signed by a state writer, and a state writer's commit can already
  move the active release one step back (a rollback needs no operator signature, 0095);
- every reader walks every commit from the seed before a gate runs, so claim traffic would lengthen that walk;
- a change to the verifier's modules leaves the hooks stale until an operator reinstalls them, and ships only as a
  confirmed release.

A remote routine needs to write with no operator present, from the git host. If its key were a state writer it could
write a rollback record. The brief asks that nothing a routine writes can turn a no into a yes.

## Options considered

| Option | For | Against |
|---|---|---|
| New record kinds in 0089's layout (`claims/`, `inbox/`, `routines/`), and a scoped routine key in `state_writers` | One repository, as the design docs say | Changes the verifier and the operator list's shape; the routine key's scope becomes a rule inside the verifier, where one mistake gives it a rollback; claim traffic in the history every gate run verifies |
| A second branch of the same repository | One repository | 0089's hook refuses every ref but `state`, and a real host protects per branch at best |
| **A second repository on the same host, the work state, with a hook of its own; the confirmation state stays as 0089 built it** | The routine key is not a writer of the confirmation state at all, so it cannot confirm, apply, roll back or revoke by construction; P18's verifier is untouched | Two repositories to fetch; "the state repo" of the design docs becomes two |
| Claims through a tracker's assignment | The architecture allows it where intake uses a tracker | No tracker at L1 |

## Decision

1. **Two repositories.** The *confirmation state* (0089) holds what is in force and why. The *work state* holds what
   is being done: one branch, `refs/heads/work`, on the same host.
2. **Layout of the work state**, records only added, as in 0089:
   - `tasks/<task>.json`: a work item (id, type, scope, origin);
   - `claims/<task>/<n>.json`: claim number `n` of a task (holder, writer key, time, expiry);
   - `renewals/<task>/<n>/<k>.json`: the holder is alive; moves the expiry;
   - `ended/<task>/<n>.json`: how a claim ended (`done`, `parked`, `requeued`, `expired`);
   - `waiting/<request>.json` and `settled/<request>.json`: a request the scheduler parked for operators, and its end;
   - `inbox/<operator>/<request>/<n>.json`: a notification entry (0113);
   - `selftests/<release>/<n>.json`: a self-test ran on a machine (0116);
   - `pause/<n>.json` and `pause-cleared/<n>.json`: the global stop and its end;
   - `routines/<routine>/...`: what remote routines write (0115), and nothing else of theirs.
3. **A claim** is a commit that adds `claims/<task>/<n>.json` on the tip the claimant saw. Two factories that claim
   the same task build on the same tip; the host updates the ref once and refuses the other push as not a
   fast-forward. The loser fetches, sees the claim and moves on. A push that lost only to an unrelated commit is
   rebuilt on the new tip and tried again.
4. **Expiry.** A claim holds until its expiry, moved by renewals. After that anyone may add
   `ended/<task>/<n>.json` with `expired`, and only then is claim `n+1` valid. A holder that went silent stops
   renewing; nothing else is needed from it.
5. **`fold`** (`work.py`) turns the history into the work state and refuses a commit that breaks a rule: a claim on a
   task that has a live claim, a claim number that skips, an `expired` record before the expiry, a path outside the
   layout, a record changed or removed, a writer outside its scope. The hook runs `fold` on a push; every scheduler
   runs it on what it fetched. As in 0089 the hook is consistency and the reader's check is the one that counts.
6. **Writers.** Commits are signed. Scheduler commits by a key that the confirmation state names: the writer pinned at
   its seed or an operator's `state_writers` (0104). Routine commits by a key that the active confirmed release
   names in `host/p20/routine-writers.json`, which is part of a release's `extra/` tree already. So both sets of
   keys change only by a confirmed request, and the work state's hook and readers take them from the verified
   confirmation state.
7. **The pause file.** `pause/<n>.json` is one commit by any scheduler writer. `pause-cleared/<n>.json` counts only
   if it carries an operator's presence signature over the pause record's hash, checked with P18's signature code
   against the operator list in force. The scheduler and every routine read the pause state before dispatching.
8. **Time.** The hook compares expiries with its host's clock. The local bare adapter can be given a clock file, which
   is how the tests run it on the injected clock; a real host's clock is its own.
9. **Budget holds** belong here too (cost model, "Reservation"). They are not built: P20 spends nothing.

## Consequences

- The design docs' "state repository" is two repositories with different writers. Reported as a correction.
- A real git host has no pre-receive hook on most plans. There the work state's rules are enforced by readers only,
  and by whatever branch protection the host has. P9 has to say what that leaves.
- A process with the operator's rights holds a scheduler writer key and can claim, release and pause. It cannot
  clear a pause, and nothing in the work state changes what is in force.
- Clearing a pause is a presence-signed record, not a request with a semantic diff. That is less than "a Red Zone
  change" in full; it is what P20 needs for its corpus case and is named in the report.

## Re-evaluate when

P9 picks a host; budget holds are built; the confirmation state gets signed checkpoints (gates doc, measure 2), which
would let a closed layout grow without ending its history.
