# 0115 Remote routines write notes under their own folder of the work state, with a key no confirmation rule knows

Date: 2026-12-20
Capability: scheduled routines (Z1, remote), P20 step 6
Code (planned): `prototypes/p20-scheduler/src/p20/routines.py`, `prototypes/p20-scheduler/workflows/routines.yml`,
`host/p20/routine-writers.json`, `host/p20/{create-scratch-repository,run-workflow}.sh`
Relates to: 0089 (only Z1's state writers sign commits to the state repository), 0110 (the work state), cost model
"Scheduled routines are deterministic", "Levers for routine minutes", "No recursion"

## Status

Adopted for P20. Written before the code. Schedule drift and billed-minute rounding (G14) stay with P6.

## Context

The architecture says routines "write factory state back to git" and "hold the only credentials that write factory
state with no operator present". 0089 says only Z1's state writers sign commits to the state repository, and a state
writer's commit can roll the active release back. A key in the git host's secret store is readable by whoever
controls a workflow run there, so it must be worth as little as possible.

## Options considered

| Option | For | Against |
|---|---|---|
| A routine writer key in the operator list's `state_writers`, with a narrower scope | One repository | The scope is a new rule in the verifier; without it the key can write a rollback. Changes the operator list's shape |
| **Routines write only under `routines/` of the work state (0110); schedulers read that as data** | The key writes nothing that the confirmation state's hook or readers accept; a note can only say "this is due" | A second repository; a note has effect only when a scheduler acts on it |
| Routines only open issues or set commit statuses | No key that writes git | Host-specific; a scheduler would poll the host's API; nothing to verify offline |

## Decision

1. **A routine writes notes**, each a file under `routines/<routine>/` in the work state, in a commit signed by the
   routine key. The work state's hook and `fold` refuse any other path from that key (0110 point 5). The key is named
   in `host/p20/routine-writers.json` of the active confirmed release, so adding or changing it is a release request.
2. **Notes are a fixed vocabulary**, read as data: `claim-expired {task, claim}`, `reminder {request, operator, n}`,
   `self-test-due {release, slot}`. `fold` gives a note effect only if the records agree: a `claim-expired` note
   counts only for a claim whose expiry has passed at the commit's time; a `reminder` only for a request that is
   waiting on that operator; a `self-test-due` only asks, and the scheduler decides when (0116). A note of any other
   kind, or with any other field, is refused.
3. **What a routine can never do**: confirm, approve a pull (a local ledger entry), roll back (local, or 0095's
   record in a repository it cannot write), clear the pause (needs a presence signature), move the active pointer, or
   write a task. A routine that finds work for an agent would write a note that a scheduler turns into a task after
   checking it; none of P20's three does.
4. **Three routines**, one entry point each (`python -m p20.routines <name>`), stdlib and git only, no factory import
   beyond `p20.routines` itself, so the file runs from a bare copy on the host:
   - `claim-expiry`: a note for every claim past its expiry with no `ended` record;
   - `reminders`: a note for every waiting request and operator whose next reminder is due;
   - `self-test-due`: a note when the newest `selftests/` record of the active release is older than the policy
     interval.
5. **First step.** Each routine hashes its inputs (the folders it reads, never `routines/`) and reads the time of its
   next due work from its own last note. Same hash and not yet due: it exits before doing anything else.
6. **No recursion.** A routine's inputs exclude `routines/`, so its own commit changes no routine's inputs. The
   workflow runs on a schedule and by manual dispatch only, never on a push. The scheduler counts notes per routine
   per hour; above the policy rate it sets the pause for that routine and tells the operator (cost model, runaway
   signals).
7. **The clock** is an argument (`--now`), the host's clock by default, so the three run on the injected clock
   against the local bare remote.
8. **On a real host**: one workflow file with one job that runs the three entry points, a timeout of 3 minutes, the
   routine key from the host's secret store as the commit-signing and push key (a deploy key with write access to
   the scratch repository's work branch). The operator creates the repository and the secret. P20 runs it a handful
   of times by manual dispatch, to check that the identity works.

## Consequences

- "Routines write factory state" becomes "routines write notes that schedulers check". A claim is not freed by the
  routine; it is freed by the rule that its expiry passed, which the note makes visible. If every scheduler is off,
  the note waits.
- A stolen routine key can fill `routines/` with notes. Notes that disagree with the records are refused; notes that
  agree are true. The cost is noise and the rate limit of point 6.
- On a host without pre-receive hooks the path rule is enforced by readers and by branch protection only.

## Re-evaluate when

P6 measures routine minutes; P9 picks a host; a routine appears that must create work for an agent.
