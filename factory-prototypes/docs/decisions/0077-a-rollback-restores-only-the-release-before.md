# 0077 A rollback restores only the release before the current one, once

Date: 2026-12-19
Capability: automatic rollback (Z1), P18 review round 1, finding V3
Amends: 0070 point 2 (which targets are valid) and point 4 (the fall-back to an older release, which goes)
Code (planned): `prototypes/p18-confirmation-flow/src/p18/{verifier,rollback,request,state,codes}.py`,
`prototypes/p18-confirmation-flow/tests/attacks.py`

## Status

Adopted for P18. Written before the code.

## Context

The decided rule: an automatic rollback to a confirmed release needs no new signature. 0070 point 2 made any release a
valid target that was once active by a verified request, is not revoked and does not rest only on compromised keys.
Point 4 let the default target fall back to "the next older valid one". The command picks the most recent, but the hook
is the check, and the hook accepts any valid target. The review probed it through the real hook: with releases R0, R1
and R2, a rollback from R2 straight to R0 is accepted, and then a second one from R0 forward to R2, the release whose
regression caused the first.

The monitor's signal is a line in a local ledger, which a process with the operator's rights can write (known gap, case
28). 0070 said such a process "gains a move to a release the operator confirmed and has not revoked". With the probe's
result that means the seed release, or any release from before a security fix nobody thought to revoke.

## Options considered

| Option | For | Against |
|---|---|---|
| **Only the release that was active just before, and no rollback after a rollback** | A forged signal gains one step back, to the release the operator replaced last | A regression found two releases late is not undone automatically: it takes a request |
| Keep 0070 and ask the operator to revoke every predecessor after a fix | No code | Too much to ask, and forgotten once is enough |
| A depth limit greater than one | Covers a late-found regression | Every extra step is a step a forged signal gains |

## Decision

1. **The only target is the previous release.** A rollback may restore only the release that was active immediately
   before the current one became active, and only if the current one became active by a request. If the current release
   became active by a rollback, no rollback is allowed until a request is applied.
2. **A release a rollback left is never a rollback target again.** It can become active again by a request.
3. **The rest of 0070 point 2 stays:** the target must not be revoked and must not rest only on compromised keys. If the
   previous release fails that, there is no target: 0070 point 4's fall-back to an older release goes.
4. **`check_rollback` enforces all of it**, so the state hook does. `target_for` proposes only what it accepts.
5. **Corpus case 28 gets three rows:** skip a release, go forward to the regressed release, two rollbacks in a row.

## Consequences

- A forged monitor signal gains at most: the release the operator last replaced, once. The README's known gap 28 says
  that.
- When the previous release is revoked, an automatic rollback has nowhere to go. The factory stays on the regressed
  release until the operator confirms a request. That is a stop the operator sees, where before it was a silent move
  further back.
- A regression noticed after two releases needs a request.

## Re-evaluate when

- The monitor (P19) signs its signals or runs where Z1 cannot write: the limit of one step can then be argued again.
- An operator needs a rollback further back often enough to count.
