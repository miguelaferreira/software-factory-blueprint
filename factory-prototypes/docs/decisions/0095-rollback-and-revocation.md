# 0095 Rollback restores a release whose confirmation still verifies; revocation and a compromised key take releases out of reach

Date: 2026-12-18
Capability: automatic rollback and release revocation (Z1), P18 step 7
Code (planned): `prototypes/p18-confirmation-flow/src/p18/{rollback,verifier}.py`, `shared/factory/events.py`
Relates to: Q2 of the gates doc (a rollback to a confirmed release needs no new signature), 0089, 0094

## Status

Adopted for P18. Written before the code.

## Context

Q2 lets Z1 move the active pointer back without an operator. That is the one change of effect in the state repository
with no presence signature on it, so it is the one an escaped process can make with the state writer's key alone. The
question is what such a move can reach.

## Ways to misuse a rollback

| # | Way | Answer |
|---|---|---|
| 1 | Roll back to a release with a known hole | Revocation: a revoked release is never a target |
| 2 | Roll back to a tree that was never confirmed (a candidate, a rejected request) | A target must have been active through a verified apply or the seed |
| 3 | Roll back to a release confirmed by a key since found compromised | A key retired as `compromised` takes every release it confirmed out of reach |
| 4 | Roll back to a release confirmed under an older operator list | Allowed when the keys were retired as `rotated` or `lost`: the signature was good when made, and the history fixes the order. Refused for `compromised` |
| 5 | Trigger a rollback from text an agent wrote | The command takes a ledger entry, not text; the entry must be the monitor's typed signal |
| 6 | Move the pointer directly and call it a rollback | The state hook and every reader check the rollback record against these rules |
| 7 | Roll back and forth to keep the factory on old gates, or to stop work | Each rollback is a record and a ledger finding; a second rollback within the window raises a health finding. Not prevented |
| 8 | Forge the signal: a user-rights process writes a monitor entry in the local ledger | Not stopped: the ledger is a local file. What the forger gains is bounded by rows 1 to 4 |

## Decision

1. **A rollback record** (`rollbacks/<sequence>.json`) names the release left, the target, and the signal: the ledger
   entry's sequence, hash, source and kind. The commit that adds it changes `active.json` to the target and nothing
   else. It needs no operator signature (Q2).
2. **A target is valid only if**, in the verified history: it was the active release at some commit, by a verified
   apply or by the seed; no `revocations/<target>.json` exists; and none of the keys whose confirmations applied it is
   now retired as `compromised`. The state hook and every reader apply this rule.
3. **Only the monitor's signal triggers it.** `rollback --signal <ledger sequence>` reads that entry from the ledger and
   requires source `monitor` and kind `release-regression`, a typed event with the release, the metric and the
   numbers. The command has no argument that takes text. In the prototype a second command, standing in for the monitor,
   writes that event from a regression measurement. A cell's reports reach the ledger under a cell's or the broker's
   source and can never be that entry.
4. **The default target** is the previous active release. If it is not valid, the next older valid one. If there is
   none, the rollback is refused and a finding is written; the gates keep running on the current release.
5. **Revocation** is a request of kind `revocation` (0091): strengthening, one signature. Its apply adds
   `revocations/<release>.json`. Revoking the active release is refused: the operator confirms a new release first. A
   release request may also list releases it revokes ("this fixes a hole; do not go back"), shown in the request.
6. **After a rollback** Z1 installs the target's gate store from the state repository, as apply does. If the target's
   runner code differs from the checkout, the runner's start check fails (0094) and gates give no result until the
   checkout is at the release's factory commit, which the record names. P18 does not move Z1's own code.
7. **Ledger events:** `release-regression` (monitor), `release-rolled-back`, `rollback-refused`, `release-revoked`.

## Options considered

| Option | Verdict |
|---|---|
| Rollback as an ordinary signed request | Contradicts Q2, and a regression at night waits for the operator |
| Rollback to any earlier tree in `releases/` | Row 2 |
| **Rollback only to a release that was active, is not revoked and rests on no compromised key** | Chosen |
| A floor: never older than N releases | Arbitrary. Revocation says the same thing with a reason |
| Releases confirmed under any retired key are out of reach | A lost key would then cost every rollback target. `compromised` is the case that matters |

## Consequences

- What an escaped process gains from the state writer's key: a move to an older release the operator signed and has not
  revoked. Revoking releases with known holes is therefore part of fixing a hole, not housekeeping.
- A rollback across a code change stops the gates until someone moves the checkout. That fails closed, and it means a
  fully automatic rollback is only automatic for gate-store releases. Reported as a limit of the prototype.
- The rollback record's signal is checked for shape by the hook, which cannot see the ledger.

## Re-evaluate when

Z1 runs from an installed release (then a code rollback can be automatic); P19 builds the real monitor and its
tolerances; a second rollback in a week happens for real.
