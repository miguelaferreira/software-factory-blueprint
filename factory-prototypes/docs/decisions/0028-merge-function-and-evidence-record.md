# 0028 The merge function is pure, and its input is an evidence record the ledger has seen

Date: 2026-12-16
Capability: merge decision (Z1)
Code: `prototypes/p14-gate-core/src/p14/merge.py` (`decide`), `pipeline.py` (`evaluate`, `integrate`)

## Status

Adopted for P14.

## Context

"Nothing an agent emits is an input that can turn a no into a yes." The function that decides must have no input an agent
can write, and its input must be the thing the gates actually produced.

## Options considered

| Option | Notes |
|---|---|
| The pipeline merges when its own last step returns pass | Control flow, not a function: a bug in any step is a merge, and nothing is left to inspect |
| A function over the results held in memory | Pure, but the evidence then exists only in a process that ends |
| **A function over (keys, evidence record, policy), the record written to disk and its hash to the ledger** | Pure and replayable: the same record gives the same answer later, and the record can be handed to an auditor |

## Decision

`decide(keys, evidence, policy) -> (merge, findings)` has no side effects and reads nothing but its arguments. It answers
yes only when:

1. the record has schema 1, a result tree (40 hex digits) and the touched paths G0 found;
2. for each gate the risk tier requires, there is exactly one result, it passed, and it carries all three keys equal to
   the candidate's keys (a stale key says which: patch hash, base or gate set);
3. the tier is computed here from the touched paths (docs-only when every path is under the docs patterns, else code). The
   record's own `tier` is a claim: if it differs the answer is no;
4. G0's result tree is the record's tree, and a G2 result says how far its integrity is verified;
5. no other result under the same keys (a judge's, say) is anything but a pass: a judge can block, never approve.

The pipeline writes the record (results with their keys, tier, paths, tree, scope hash) and logs each `gate-result` with
the record's SHA-256. `integrate` recomputes the candidate's keys from the bytes it holds now, checks that the record's
hash is one the gate runner logged (a record edited on disk is refused), asks `decide`, applies the patch again and
refuses unless the tree is G0's, and only then creates the signed merge and pushes it. The remote decides again (0029).

## Consequences

- A rejection from the merge is structured like a gate's (gate `merge`, code, location, message): `stale-result` with
  `G1:base`, `gate-missing`, `evidence-not-in-ledger`, `remote-refused`.
- The ledger and the record are both Z1 files. A host-level attacker who can write both has no need of the gates.
- Two tiers only (docs-only: G0, G1; code: G0, G1, G2). More tiers add rows to the policy, not code.
- Gates run cheapest first and stop at the first that does not pass, so a rejected candidate's record holds fewer results.
  `decide` calls that incomplete, and the report shows the gate that stopped it.

## Re-evaluate when

Judges (G6) and adversaries (G7) join: their results enter the same record under the same keys, and `decide` is unchanged
except for the tier table.
