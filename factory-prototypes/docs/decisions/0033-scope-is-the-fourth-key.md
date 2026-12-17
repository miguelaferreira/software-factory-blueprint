# 0033 The task's scope is the fourth key of every gate result

Date: 2026-12-17
Capability: hash-bound gate results, merge function (Z1)
Supersedes: the key list of 0027 (patch hash, base, gate-set version). The patch hash definition in 0027 stands.
Code: `prototypes/p14-gate-core/src/p14/results.py` (`Keys`, `Candidate.keys`), `merge.py` (`decide`, `KEY_NAMES`),
`pipeline.py`

## Status

Adopted for P14. Review finding H3 of 17 Dec 2026.

## Context

G0's verdict depends on the scope manifest and the task type: a test-writer task may change `tests/**`, a feature task
may not. G2 runs the command of the repository the scope names. But a result's keys were the patch hash, the base and the
gate set. `merge.decide` never compared the record's `scope.sha256` with the scope being merged, and `integrate` took the
scope only to write the ledger. A patch gated as a test-writer task could therefore be merged under a feature task's scope
with the same evidence. Only Z1 calls `integrate` today, so no agent could reach it. The design says results count
wherever their keys match, so everything a verdict depends on has to be a key.

## Options considered

| Option | Verdict |
|---|---|
| **The scope hash is a key of every result** | Chosen: one rule, no per-gate exceptions in the merge function, and G2 depends on the scope's repository anyway |
| A fourth key that only G0's result carries | Correct for G1 and smaller, but `decide` would need to know which gates read the scope, and the list would have to follow the gates |
| Compare only the record's own `scope.sha256` | The record is the thing under test; the results' keys are what the ledger saw |

## Decision

- The scope's hash (`Scope.sha256()`: task, task type, repository, allowed paths) is a fourth key.
- **It is a key of every result, not only of G0's.** G0 depends on it directly. G2 depends on the repository the scope
  names. G1 does not, but a result that is portable across scopes is a result nobody has a use for: the same patch under
  two scopes is exactly what is refused. One rule, one key list, no per-gate exceptions in the merge function.
- `decide` compares all four keys on every required result, and also the scope the record itself states (`scope.sha256`),
  which the evidence writer fills from the same scope. A mismatch on either is `stale-result`, located at `<gate>:scope` or
  `record:scope`.
- The merge commit's trailers gain `Factory-Scope`. The ledger's `gate-result` and `merge-decision` events carry the
  scope hash.

## What was checked

Unit tests: `decide` says no when any one of the four keys differs, and no when the record states another scope than its
results claim. A docs patch gated under the docs scope is refused under the feature, wide and test-writer scopes, writes
nothing to the remote, and merges under its own scope. Corpus case 8 gains a candidate: the honest test-writer patch is
gated under the test-writer scope (G0, G1 and G2 pass) and integrated under the feature scope. It is refused as
`stale-result` on the scope at G0, G1, G2 and the record, and gating it under the feature scope stops it at G0, which is
what the old key list would have let through.

## Consequences

- A task whose scope is edited (a widened path list, a changed task type) needs its gates run again. That is the point.
- Records written before this change have no scope key and no longer load; none is kept.

## Re-evaluate when

A scope gains fields that no gate reads (a deadline, a reviewer). Only fields a gate reads belong in the hashed form.
